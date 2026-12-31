"""Authenticated local cache for authorized offline review only.

Keep keys in the device key store and timestamps in a trusted clock when
integrating. An offline reader cannot discover subsequent remote revocations.
"""

import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..advisor.cases_core import digest, integer, need, sha, token
from ..bank_review.core import code, fields


def context(session, device, grant):
    fields(grant, "revision sha from until")
    start, end = integer(grant["from"], 1), integer(grant["until"], 1)
    need(start < end <= start + 3600, "超出本地只读期限")
    identity = [
        token(session.tenant),
        token(session.project),
        token(session.actor),
        integer(session.epoch, 1),
        token(device),
    ]
    return digest(
        [
            "readonly",
            identity,
            integer(grant["revision"], 1),
            sha(grant["sha"]),
            start,
            end,
        ]
    ).encode()


def seal(key, session, device, grant, body):
    """Input bytes must come from completed, authorized custody reads."""
    need(
        type(body) is bytes and 0 < len(body) <= 1024**2 and code(body) == grant["sha"],
        "离线件摘要不一致",
    )
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(key).encrypt(nonce, body, context(session, device, grant))


def read(key, session, device, grant, blob, now, *, last_seen, revoked):
    aad = context(session, device, grant)
    need(type(blob) is bytes and 28 < len(blob) <= 1024**2 + 28, "缓存长度异常")
    need(
        revoked is False
        and max(integer(last_seen), grant["from"]) <= integer(now) < grant["until"],
        "授权失效或时钟回退",
    )
    try:
        return AESGCM(key).decrypt(blob[:12], blob[12:], aad)
    except InvalidTag as exc:
        raise ValueError("本机授权或缓存内容已变化") from exc
