"""Local-only, non-authorizing previews. Never include customer material in diagnostics."""

from __future__ import annotations

import base64
import binascii
from hashlib import sha256

from .guard import (
    MAX_BODY,
    digest,
    encoded,
    inspect_material,
    need,
    normalized,
    read_json,
)

MAX_ENVELOPE = 2 * MAX_BODY


def _attachments(items):
    need(type(items) is list and len(items) <= 100, "附件数量超限")
    names = set()
    for item in items:
        need(
            type(item) is dict and set(item) == {"name", "base64"},
            "附件格式无效",
        )
        name = item["name"]
        key = normalized(name)
        need(key not in names, "请避免附件重名")
        names.add(key)
        content = item["base64"]
        need(
            type(content) is str and len(content) <= 4 * ((MAX_BODY + 2) // 3),
            "附件过大",
        )
        try:
            data = base64.b64decode(content, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("请提供标准 Base64 附件内容") from None
        yield name, data


def diagnostics(settings, *, material_bytes=0, file_count=0):
    """Only static stage keys, finite status/transport codes and aggregate counts."""
    return {
        "schema": "ft-transfer-summary/1",
        "material_bytes": material_bytes,
        "file_count": file_count,
        "sent": False,
        "steps": [
            {
                "id": step["id"],
                "status": step["status"],
                "transports": [row["transport"] for row in step["transfers"]],
            }
            for step in settings["steps"]
        ],
    }


def preview(registry, pid, raw):
    body = read_json(raw, limit=MAX_ENVELOPE)
    required = {"revision", "catalog_revision"}
    need(
        type(body) is dict
        and required
        <= body.keys()
        <= required | {"instruction", "material", "attachments"}
        and all(type(body[key]) is int and body[key] >= 0 for key in required),
        "请提供当前工程配置与目录修订号，移除未登记字段",
    )
    material = body.get("material", {})
    need(type(material) is dict, "材料需为 JSON 对象")
    receipt = inspect_material(material, _attachments(body.get("attachments", [])))
    files = [
        {"bytes": item["bytes"], "sha256": item["sha256"]} for item in receipt["files"]
    ]
    settings = registry.preview(
        pid,
        {
            "revision": body["revision"],
            "catalog_revision": body["catalog_revision"],
            "instruction": body.get("instruction", ""),
        },
    )
    summary = diagnostics(
        settings,
        material_bytes=len(encoded(material)) if "material" in body else 0,
        file_count=len(files),
    )
    return {
        "sent": False,
        "revision": settings["revision"],
        "catalog_revision": settings["catalog_revision"],
        "constraints": settings["constraints"],
        "material_bytes": summary["material_bytes"],
        "files": files,
        "steps": [
            {k: step[k] for k in ("id", "status", "transfers", "reason")}
            for step in settings["steps"]
        ],
        "diagnostics": summary,
        # Pin the entire original request, including opaque file names and ZIP metadata.
        # The diagnostics download deliberately omits this correlation identifier.
        "digest": digest([settings["fingerprint"], sha256(raw).hexdigest()]),
    }
