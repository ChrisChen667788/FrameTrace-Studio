"""Preflight for untrusted structured project inputs. Never echo or retain payloads."""

from __future__ import annotations

import io
import json
import math
import re
import unicodedata
import zipfile
from hashlib import sha256

MAX_BODY = 2 * 1024 * 1024
KEYS = frozenset(
    [
        "authorization",
        "password",
        "apikey",
        "accesstoken",
        "apitoken",
        "cookie",
        "setcookie",
        "token",
        "privatekey",
        "bearer",
        "secret",
        "clientsecret",
        "signingkey",
        "secretkey",
        "authheader",
        "refreshtoken",
        "awssecretaccesskey",
        "passphrase",
        "密钥",
        "密码",
        "口令",
        "访问令牌",
        "prototype",
        "constructor",
    ]
)
# Keep failure paths bounded even on large, unbroken ASCII paragraphs.
SECRETS = re.compile(
    rb"(?i)-----BEGIN [a-z ]{0,20}PRIVATE KEY|(?:bearer|basic)\s+\S{5,}|sk-[a-z0-9_-]{12,}|"
    rb"(?:AKLT|AKIA|ghp_|github_pat_)[a-z0-9_-]{12,}|"
    rb"(?:api[-_ ]?key|authorization|password|client_secret|secret|private_key|token|cookie)"
    rb"""["']?\s*[:=]\s*["']?\S+|https?://[^/\s]{1,255}@|"""
    rb"(?i:[?&](?:signature|sig|x-amz-signature|x-goog-signature)=)"
)


def need(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for k, v in pairs:
        need(k not in result, "JSON 字段重复")
        result[k] = v
    return result


def read_json(raw: bytes):
    need(isinstance(raw, bytes) and len(raw) <= MAX_BODY, "配置文件过大")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("请使用完整的 UTF-8 JSON 数据") from None


def encoded(data):
    try:
        return json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ValueError("配置不是有效的 JSON") from None


def digest(data):
    return sha256(encoded(data)).hexdigest()


def normalized(value):
    need(type(value) is str and 0 < len(value) <= 4096, "名称或要求长度超出限制")
    result = " ".join(unicodedata.normalize("NFKC", value).split()).casefold()
    need(result, "任务要求不能为空")
    return result


def clean(data, limit=MAX_BODY):
    """Only JSON values. Walk before serialization to reject excessive nesting."""
    count = 0

    def visit(obj, level):
        nonlocal count
        count += 1
        need(level <= 16 and count <= 50000, "层级或字段数量超出限制")
        if type(obj) is dict:
            for k, v in obj.items():
                need(
                    type(k) is str and len(k) <= 120 and not k.startswith("__"),
                    "非法字段",
                )
                canonical = re.sub(r"[\W_]+", "", normalized(k))
                need(
                    canonical
                    and canonical not in KEYS
                    and not canonical.endswith(
                        (
                            "apikey",
                            "password",
                            "accesstoken",
                            "privatekey",
                            "clientsecret",
                        )
                    ),
                    "请移除凭据或受限字段",
                )
                visit(v, level + 1)
        elif type(obj) is list:
            for item in obj:
                visit(item, level + 1)
        elif type(obj) is str:
            need(len(obj) <= limit, "输入过大")
        else:
            need(
                obj is None
                or type(obj) in (bool, int)
                or (type(obj) is float and math.isfinite(obj)),
                "字段类型无效",
            )

    visit(data, 0)
    raw = encoded(data)
    need(len(raw) <= limit, "工作单超出容量")
    test = (
        raw if raw.isascii() else unicodedata.normalize("NFKC", raw.decode()).encode()
    )
    need(not SECRETS.search(test), "含疑似凭据，请移除后重试")
    return data


def inspect_material(data, attachments=()):
    """Fail closed for opaque files, encrypted members, expansion bombs and invalid JSON."""
    clean(data)
    n = 0
    total = 0
    files = []

    def check_file(name, raw, level):
        nonlocal n, total
        n += 1
        need(
            type(name) is str
            and type(raw) is bytes
            and len(raw) <= MAX_BODY
            and n <= 100
            and level <= 3,
            "附件超限",
        )
        need(
            name
            and len(name) <= 200
            and not (
                name.startswith("/")
                or "\\" in name
                or ".." in name.split("/")
                or ":" in name
                or "\0" in name
            ),
            "附件路径不安全",
        )
        clean(name, 2048)
        total += len(raw)
        need(total <= 8 * MAX_BODY, "附件展开超限")
        suffix = name.lower().rsplit(".", 1)[-1]
        if suffix == "zip":
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                need(len(z.infolist()) <= 100, "压缩包文件过多")
                for item in z.infolist():
                    if item.is_dir():
                        continue
                    need(
                        item.file_size <= MAX_BODY and not item.flag_bits & 1,
                        "加密或超限附件无法审查",
                    )
                    with z.open(item) as member:
                        content = member.read(MAX_BODY + 1)
                    check_file(item.filename, content, level + 1)
        else:
            need(
                suffix in {"json", "log", "md", "txt", "csv", "jsonl"},
                "附件格式须人工复核",
            )
            if suffix == "json":
                clean(read_json(raw))
            else:
                text = unicodedata.normalize("NFKC", raw.decode("utf-8-sig"))
                need(
                    "\0" not in text and not SECRETS.search(text.encode()),
                    "请移除附件中的凭据",
                )
                if suffix == "jsonl":
                    for line in raw.splitlines():
                        if line.strip():
                            clean(read_json(line))
            files.append(
                {"name": name, "bytes": len(raw), "sha256": sha256(raw).hexdigest()}
            )

    try:
        for name, raw in attachments:
            check_file(name, raw, 0)
    except (
        zipfile.BadZipFile,
        UnicodeError,
        RuntimeError,
        EOFError,
        NotImplementedError,
    ):
        raise ValueError("无法安全读取附件") from None
    return {"digest": digest(data), "files": files, "sent": False}
