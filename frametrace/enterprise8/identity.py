"""Certificate-bound OAuth 2 resource server. No access tokens in the workspace."""

import base64
import hashlib
import http.client
import json
import os
import re
import ssl
import stat
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..production import fingerprint, need
from ..studio_ops.v500 import code


def thumb(der):
    return base64.urlsafe_b64encode(hashlib.sha256(der).digest()).rstrip(b"=").decode()


def private_file(path: Path, cap=65536):
    # Integrators must keep the enclosing directory private, too.
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as src:
        info = os.fstat(src.fileno())
        need(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.geteuid()
            and info.st_mode & 0o077 == 0
            and 0 < info.st_size <= cap,
            "凭证和授权文件必须为当前服务账户私有的普通文件",
        )
        data = src.read(cap + 1)
        need(0 < len(data) <= cap, "文件长度不符")
        return data


def https(url, origin=False):
    u = urllib.parse.urlsplit(url)
    need(
        u.scheme == "https"
        and u.hostname
        and not u.username
        and "@" not in u.netloc
        and not u.query
        and not u.fragment
        and (not origin or u.path in ("", "/")),
        "请输入无口令和查询串的 HTTPS 地址",
    )
    return u


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Binding(Config):
    tenant: str
    pid: str
    name: str
    sub: str = Field(min_length=1, max_length=255)
    client_id: str = Field(min_length=1, max_length=255)
    role: Literal["worker", "maker", "review", "owner"]
    review_scope: Literal["engineering", "appearance"] | None = None
    cert: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")
    until: int = Field(gt=0, le=2**40)

    @model_validator(mode="after")
    def valid_codes(self):
        need(
            (self.role == "review") == bool(self.review_scope),
            "复审成员须绑定唯一复审职责",
        )
        for name in (self.tenant, self.pid, self.name):
            need(name == code(name), "标识须规范化")
        return self

    def identity(self, issuer):
        return "oauth:" + fingerprint([issuer, self.model_dump(exclude={"until"})])


class Policy(Config):
    bindings: list[Binding] = Field(max_length=10000)

    @model_validator(mode="after")
    def unique(self):
        for attribute in ("name", "cert", "sub"):
            need(
                len({(b.tenant, b.pid, getattr(b, attribute)) for b in self.bindings})
                == len(self.bindings),
                "同一租户项目中成员名、证书或主体重复",
            )
        return self


class Provider(Config):
    issuer: str
    introspection: str
    audience: str = Field(min_length=1)
    client_id: str = Field(min_length=1)
    secret_file: str
    ca: str
    policy: str

    @model_validator(mode="after")
    def valid_urls(self):
        https(self.issuer)
        https(self.introspection)
        return self

    def rules(self):
        try:
            return Policy.model_validate_json(private_file(Path(self.policy), 2**22))
        except (OSError, ValueError, RecursionError):
            raise HTTPException(503, "组织授权策略暂不可用") from None

    def introspect(self, token):
        # HTTPS direct, no redirects or environment proxy. RFC 6749 §2.3.1
        try:
            secret = private_file(Path(self.secret_file), 4096).decode().strip()
            need(bool(secret), "凭据为空")
            endpoint = https(self.introspection)
            context = ssl.create_default_context(cafile=self.ca)
            url = urllib.parse.urlencode(
                {"token": token, "token_type_hint": "access_token"}
            )
            client = ":".join(
                urllib.parse.quote_plus(x) for x in (self.client_id, secret)
            )
            auth = "Basic " + base64.b64encode(client.encode()).decode()
            conn = http.client.HTTPSConnection(
                endpoint.hostname, endpoint.port, timeout=4, context=context
            )
            try:
                conn.request(
                    "POST",
                    endpoint.path or "/",
                    body=url,
                    headers={
                        "Authorization": auth,
                        "Content-Type": "application/x-www-form-urlencoded",
                        "Accept": "application/json",
                    },
                )
                result = conn.getresponse()
                need(
                    result.status == 200
                    and result.headers.get_content_type() == "application/json",
                    "身份服务未受理",
                )
                body = result.read(65537)
                need(0 < len(body) <= 65536, "内省响应超限")
                info = json.loads(body)
                need(isinstance(info, dict), "内省响应无效")
                return info
            finally:
                conn.close()
        except (OSError, ValueError, http.client.HTTPException, RecursionError):
            raise HTTPException(503, "身份服务不可用，访问已阻断") from None

    def principal(self, req):
        header = req.headers.getlist("authorization")
        match = (
            re.fullmatch(r"Bearer ([A-Za-z0-9._~+/-]{1,8192}={0,2})", header[0])
            if len(header) == 1
            else None
        )
        peer = req.scope["state"].get("peer_cert")
        if not (peer and match and req.scope["scheme"] == "https"):
            raise HTTPException(401, "请提供组织签发的证书绑定访问令牌")
        return Principal(self, match.group(1), peer[0], peer[1], peer[2])


@dataclass(frozen=True)
class Principal:
    provider: Provider
    token: str = field(repr=False)
    cert: str
    cert_until: int
    loopback: bool

    def authorize(self, key):
        policy = self.provider.rules()
        rule = next(
            (
                b
                for b in policy.bindings
                if (b.tenant, b.pid) == key[:2] and b.cert == self.cert
            ),
            None,
        )
        if not rule or rule.until <= time.time() or self.cert_until <= time.time():
            raise HTTPException(403, "节点无项目授权")
        info = self.provider.introspect(self.token)
        aud = info.get("aud")
        cnf = info.get("cnf")
        now = time.time()
        scope = info.get("scope")
        if not (
            info.get("active") is True
            and info.get("iss") == self.provider.issuer
            and (
                aud == self.provider.audience
                or isinstance(aud, list)
                and self.provider.audience in aud
            )
            and info.get("sub") == rule.sub
            and info.get("client_id") == rule.client_id
            and type(info.get("exp")) is int
            and info["exp"] > now
            and all(
                type(info.get(k, 0)) is int and info.get(k, 0) <= now
                for k in ("nbf", "iat")
            )
            and type(cnf) is dict
            and cnf.get("x5t#S256") == self.cert
            and isinstance(scope, str)
            and "ft:" + rule.role in scope.split()
            and (not rule.review_scope or "ft:" + rule.review_scope in scope.split())
        ):
            raise HTTPException(401, "组织令牌无效或权限不匹配")
        return Authorization(
            self,
            rule,
            min(rule.until, self.cert_until, info["exp"]),
            fingerprint(policy.model_dump()),
        )


@dataclass(frozen=True)
class Authorization:
    principal: Principal
    rule: Binding
    expires: int
    policy_digest: str

    def check(self):
        policy = self.principal.provider.rules()
        if self.expires <= time.time() or self.policy_digest != fingerprint(
            policy.model_dump()
        ):
            raise HTTPException(403, "组织策略变化或授权过期，已撤销操作")
        return policy

    def sync(self, db):
        rules = self.check().bindings
        rule = self.rule
        issuer = self.principal.provider.issuer
        key = (rule.tenant, rule.pid)
        need(
            not db.execute(
                "select 1 from ft8_member where tenant=? and pid=? and keyhash not like 'oauth:%'",
                key,
            ).fetchone(),
            "此团队已使用本地凭证，请单独创建组织团队",
        )
        db.execute("insert or ignore into fleet86_scopes values(?,?)", key)
        active = {
            b.identity(issuer): b
            for b in rules
            if (b.tenant, b.pid) == key and b.until > time.time()
        }
        # Drop revoked bindings in this scope only. Do not overwrite local members.
        for row in db.execute(
            "select keyhash from ft8_member where tenant=? and pid=? and keyhash like 'oauth:%'",
            key,
        ).fetchall():
            prior = row[0]
            if prior not in active:
                db.execute("delete from ft8_member where keyhash=?", (prior,))
                db.execute(
                    "update team86_jobs set state='cancelled',until=0,version=version+1,lease=null where actor_key=? and state in ('queued','running')",
                    (prior,),
                )
                db.execute(
                    "update team86_jobs set until=0 where holder=? and state='running'",
                    (prior,),
                )
            else:
                db.execute(
                    "update ft8_member set until=min(until,?) where keyhash=?",
                    (active[prior].until, prior),
                )
        identity = rule.identity(issuer)
        other = db.execute(
            "select keyhash from ft8_member where tenant=? and pid=? and name=?",
            (*key, rule.name),
        ).fetchone()
        need(not other or other[0] == identity, "项目成员代号已占用")
        db.execute(
            """insert into ft8_member(pid,tenant,name,role,until,keyhash) values(?,?,?,?,?,?)
                   on conflict(keyhash) do update set until=excluded.until""",
            (
                rule.pid,
                rule.tenant,
                rule.name,
                rule.role,
                min(rule.until, self.principal.cert_until),
                identity,
            ),
        )
        return identity
