"""Offline, project-scoped detached approvals. Private keys never enter the studio."""

import argparse, base64, getpass, hashlib, json, os, time, stat
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PublicKey,
    Ed25519PrivateKey,
)
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.exceptions import InvalidSignature
from .production import need, seq, compact
from .studio_ops.v500 import code


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def strict(raw):
    def unique(pairs):
        d = dict(pairs)
        need(len(d) == len(pairs), "JSON 含重复字段")
        return d

    def invalid(_):
        raise ValueError("不接受非有限数值")

    need(len(raw) <= 4_000_000, "单据 JSON 超过 4 MB")
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid)


def encode(obj):
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def subject(ctx, kind, detail):
    return dict(
        format="ft-approval/1",
        project=ctx.pid,
        revision=ctx.v,
        kind=kind,
        detail=detail,
    )


def identifier(s):
    need(code(s) == s, "标识不能包含外侧空白")
    return s


def registry(ctx):
    path = os.environ.get("FT_TRUST_FILE")
    need(path, "未配置独立签发人名册 FT_TRUST_FILE")
    f = Path(path)
    need(
        f.is_absolute()
        and f.is_file()
        and not f.is_symlink()
        and not (f.stat().st_mode & 0o022),
        "名册须为受保护的绝对路径文件",
    )
    need(
        not f.resolve().is_relative_to(ctx.store.root.resolve()), "名册须独立于工程目录"
    )
    raw = strict(f.read_bytes())
    need(raw["project"] == ctx.pid, "名册不适用于当前工程")
    keys = {}
    people = set()
    for rec in seq(raw["keys"], 500):
        kid = identifier(rec["id"])
        person = identifier(rec["person"])
        pk = bytes.fromhex(rec["public"])
        need(
            len(pk) == 32 and kid not in keys and pk not in people, "签发密钥重复或无效"
        )
        people.add(pk)
        identifier(rec["org"])
        identifier(rec["role"])
        need(
            type(rec["enabled"]) is bool
            and all(type(rec[x]) is int for x in ("from", "until")),
            "名册状态或有效期无效",
        )
        scopes = raw.get("organizations", {})
        need(
            rec["org"] in seq(scopes.get(rec["role"], []), 100), "角色未获指定组织授权"
        )
        keys[kid] = rec
    return keys


def validate(keys, payload, envelope, role, org=None):
    return check_digest(keys, sha(encode(payload)), envelope, role, org)


def check_digest(keys, expected, envelope, role, org=None):
    kid = identifier(envelope["key"])
    now = int(time.time())
    key = keys.get(kid)
    need(
        key
        and key["enabled"]
        and key["role"] == role
        and (not org or key["org"] == org),
        "签发角色、机构或撤销状态不符合要求",
    )
    start, end = envelope["issued"], envelope["expires"]
    need(
        type(start) is int
        and type(end) is int
        and key["from"] <= start <= now < end <= key["until"]
        and end - start <= 90 * 86400,
        "签名已过期、超期或尚未生效",
    )
    meta = dict(key=kid, issued=start, expires=end, digest=expected)
    need(
        set(envelope) == set(meta) | {"signature"}
        and envelope["digest"] == meta["digest"],
        "签名内容与工程、修订或本次原件不符",
    )
    try:
        sig = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key["public"])).verify(
            sig, encode(meta)
        )
    except (ValueError, TypeError, InvalidSignature) as exc:
        raise ValueError("独立签名无效") from exc
    return key["person"]


def sign(payload, kid, private, days):
    need(type(days) is int and 1 <= days <= 90, "签发期限应为 1 至 90 天")
    now = int(time.time())
    meta = dict(
        key=identifier(kid),
        issued=now,
        expires=now + days * 86400,
        digest=sha(encode(payload)),
    )
    return dict(meta, signature=base64.b64encode(private.sign(encode(meta))).decode())


def main():
    p = argparse.ArgumentParser(
        description="独立签发人离线签名，仅使用本人加密的 Ed25519 PEM"
    )
    p.add_argument("request", type=Path)
    p.add_argument("id")
    p.add_argument("pem", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--days", type=int, default=14)
    a = p.parse_args()
    payload = strict(a.request.read_bytes())
    need(payload["format"] == "ft-approval/1", "请求格式错误")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    need(
        input("核对原件、范围、项目与责任后，键入签发人代号确认 ").strip() == a.id,
        "已取消",
    )
    need(
        stat.S_IMODE(a.pem.stat().st_mode) & 0o077 == 0 and not a.pem.is_symlink(),
        "密钥文件须仅本人可读",
    )
    secret = load_pem_private_key(
        a.pem.read_bytes(), getpass.getpass("本地密钥口令 ").encode()
    )
    need(isinstance(secret, Ed25519PrivateKey), "只接受 Ed25519 密钥")
    with a.out.open("x", encoding="utf8") as f:
        f.write(compact(sign(payload, a.id, secret, a.days)))


if __name__ == "__main__":
    main()
