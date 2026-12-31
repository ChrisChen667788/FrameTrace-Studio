"""Change only the embedded V301 Face texture, preserving the original package."""

from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from PIL import Image

from . import blend_takeover as native
from .blend_bundle import ROOT, digest, encode, read
from .production import need

SCRIPT = Path(__file__).with_name("blend_texture_worker.py")
NAME = "surface.png"
KEY = "image:" + NAME


def clean_png(raw):
    """Preserve exact bytes. Reject hidden text, private chunks and trailing data."""
    pos = 8
    while pos + 12 <= len(raw):
        size = int.from_bytes(raw[pos : pos + 4], "big")
        kind = raw[pos + 4 : pos + 8]
        pos += size + 12
        if kind == b"IEND" and size == 0 and pos == len(raw):
            return
        need(
            kind in (b"IHDR", b"IDAT", b"gAMA", b"cHRM", b"sRGB", b"pHYs", b"sBIT"),
            "新贴图包含附加信息，请导出无元数据的 RGB PNG",
        )
    raise ValueError("新贴图不完整或含尾随数据，请重新导出")


def pixels(raw):
    native.validate_surface(raw)
    try:
        with Image.open(BytesIO(raw), formats=("PNG",)) as im:
            return im.size, digest(im.tobytes())
    except (OSError, SyntaxError, OverflowError) as exc:
        raise ValueError("无法解码 RGB 贴图，请重新导出") from exc


def plan(files, texture):
    """Compute allowed changes directly from the two authorized input surfaces."""
    need(NAME in files, "原包未提供表面贴图，请先在 V301 打包带贴图的工程")
    original = json.loads(files["scene.json"])
    old_hash = digest(files[NAME])
    need(
        original["packed_sha256"].get(KEY) == old_hash and KEY in original["embedded"],
        "原贴图与嵌入表面不一致",
    )
    size, pixel_hash = pixels(texture)
    clean_png(texture)
    need((size, pixel_hash) != pixels(files[NAME]), "新旧贴图像素相同，未生成重复副本")
    new_hash = digest(texture)
    expected = {
        **original,
        "packed_sha256": {**original["packed_sha256"], KEY: new_hash},
    }
    return expected, {
        "material": "Face",
        "image": NAME,
        "from_sha256": old_hash,
        "to_sha256": new_hash,
        "size_px": list(size),
        "worker_sha256": digest(SCRIPT.read_bytes()),
        "unchanged_fields": sorted(original.keys() - {"packed_sha256"}),
        "internal_use_confirmed": True,
    }


def replace(files, texture, scratch):
    """Input has already passed the anchored archive audit, before any Blender invocation."""
    expected, change = plan(files, texture)
    native.reopen(files, scratch)
    native_bytes, edited = native.worker(
        "retexture",
        files[ROOT],
        assets={NAME: texture},
        scratch=scratch,
        surface_change={"old_sha256": change["from_sha256"], "size": change["size_px"]},
    )
    native.compare(expected, edited, expected["label"])
    # A clean process receives the saved .blend only, without either PNG.
    _, after = native.worker("inspect", native_bytes, scratch=scratch)
    native.compare(expected, after, expected["label"])
    changed = {**files, ROOT: native_bytes, NAME: texture, "scene.json": encode(after)}
    native.check_scene(after, changed)
    return changed, change


def check_receipt(files, receipt):
    """A receipt is independently supplied, but its scene claims must still match."""
    scene = json.loads(files["scene.json"])
    claims = {
        "state": "review",
        "reopened": True,
        "internal_only": True,
        "independent_acceptance": False,
        "manufacturing_approved": False,
        "verified_members": len(files),
        "required_members": len(files),
        "source_hashes": sorted({digest(raw) for raw in files.values()}),
        "label": scene["label"],
        "blender": scene["blender"],
        "cameras": len(scene["cameras"]),
    }
    need(
        all(encode(receipt.get(k)) == encode(v) for k, v in claims.items()),
        "回执中的工程信息或交接状态不符",
    )


def verify_return(folder, source, parent, raw, receipt, *, expected_texture=None):
    """Compare two separately authenticated deliveries, with no code from either one."""
    before, original_check, _ = read(source, parent["manifest_sha256"])
    after, check, _ = read(raw, receipt["manifest_sha256"])
    need(
        original_check["ok"] and check["ok"],
        "请先分别核对原包和返回包，补齐清单中缺失或不符的文件",
    )
    need(
        receipt.get("parent_manifest_sha256") == parent["manifest_sha256"]
        and digest(source)
        == receipt.get("source_archive_sha256")
        == parent.get("archive_sha256")
        and digest(raw) == receipt.get("archive_sha256"),
        "返回包与原交接记录不匹配，请核对两份独立回执",
    )
    need(before.keys() == after.keys(), "原包和返回包的文件清单有出入")
    changes = sorted(k for k in before if before[k] != after[k])
    need(changes == sorted([ROOT, NAME, "scene.json"]), "文件改动范围超出换贴图要求")
    if expected_texture is not None:
        need(
            after[NAME] == expected_texture,
            "返回贴图不匹配原定素材，请核对冻结题面和获准图片",
        )
    expected, change = plan(before, after[NAME])
    need(
        encode(receipt.get("texture_change")) == encode(change),
        "换贴记录不符，请核对图片及接收端工具版本",
    )
    native.compare(expected, json.loads(after["scene.json"]), expected["label"])
    check_receipt(before, parent)
    check_receipt(after, receipt)
    native.reopen(before, folder)
    native.reopen(after, folder)
    result = {
        "state": "review",
        "internal_only": True,
        "reopened": True,
        "independent_acceptance": False,
        "manufacturing_approved": False,
        "parent_manifest_sha256": parent["manifest_sha256"],
        "manifest_sha256": receipt["manifest_sha256"],
        "source_archive_sha256": digest(source),
        "archive_sha256": digest(raw),
        "changed_members": changes,
        "expected_texture_checked": expected_texture is not None,
        "members": [
            {"id": k, "before": digest(before[k]), "after": digest(after[k])}
            for k in sorted(before)
        ],
        "texture_change": change,
        "cameras": len(expected["cameras"]),
        "blender": expected["blender"],
    }
    (folder / "lineage.json").write_bytes(encode(result))
    return result, check
