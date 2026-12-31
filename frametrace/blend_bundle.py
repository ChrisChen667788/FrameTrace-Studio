"""Portable internal Blender bundles. Inspect bytes in memory, never extract a ZIP."""

from __future__ import annotations

import json
import stat
import struct
import zipfile
import zlib
from hashlib import sha256
from io import BytesIO

from .blend_deps import audit, recover, validate_paths
from .production import need

MIB = 1024**2
LIMIT = 40 * MIB
INDEX = "manifest.json"
ROOT = "studio.blend"
WORKER = "scripts/blend_worker.py.txt"
OPTIONAL = {"label.ttf", "label.otf", "surface.png"}
LINKS = {
    ROOT: ["scene.json", "source.blend", "versions.json"],
    "source.blend": ["model.glb", "recipe.json"],
    "versions.json": [WORKER],
    "model.glb": [],
    "scene.json": [],
    "recipe.json": [],
    WORKER: [],
}


def digest(raw):
    return sha256(raw).hexdigest()


def encode(value):
    return json.dumps(
        value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False
    ).encode()


def members(raw):
    """Bound ZIP directory, entry count and content before reading any file."""
    need(
        type(raw) is bytes and 22 <= len(raw) <= LIMIT, "请选择不超过 40 MiB 的交接 ZIP"
    )
    end = raw[-22:]
    tag, disk, part, here, count, size, start, comment = struct.unpack("<4s4H2IH", end)
    need(
        raw[:4] == b"PK\x03\x04"
        and tag == b"PK\x05\x06"
        and disk == part == comment == 0
        and 0 < here == count <= 128
        and size <= 128 * 1024
        and start + size == len(raw) - 22
        and raw[start : start + 4] == b"PK\x01\x02",
        "仅接受标准单卷 ZIP，至多 128 件，不含注释或 ZIP64",
    )
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            need(len(entries) == count, "交接包目录项数量不符")
            validate_paths(e.orig_filename for e in entries)
            total = 0
            for e in entries:
                total += e.file_size
                need(
                    e.filename == e.orig_filename
                    and stat.S_IFMT(e.external_attr >> 16) in (0, stat.S_IFREG)
                    and not (e.external_attr & 16 or e.flag_bits & 65)
                    and e.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    and 0 <= e.header_offset < start
                    and e.extract_version <= 20
                    and struct.unpack_from("<H", raw, e.header_offset + 4)[0] <= 20
                    and not struct.unpack_from("<H", raw, e.header_offset + 6)[0] & 65,
                    "仅接受普通、未加密的存储或 Deflate 文件",
                )
                need(
                    e.file_size <= (256 * 1024 if e.filename == INDEX else LIMIT)
                    and total <= 80 * MIB
                    and e.file_size <= max(MIB, 200 * e.compress_size),
                    "文件大小或压缩比超过交接上限",
                )
            result = {}
            for e in entries:
                data = archive.read(e)
                need(len(data) == e.file_size, "交接件内容不完整")
                result[e.filename] = data
            return result
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        EOFError,
        RuntimeError,
        struct.error,
        zlib.error,
        UnicodeError,
        OverflowError,
    ) as exc:
        raise ValueError("交接包内容损坏，请重新复制或导出") from exc


def pack(files):
    validate_paths(files)
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for key, data in sorted(files.items()):
            archive.writestr(zipfile.ZipInfo(key), data)
    need(buf.tell() <= LIMIT, "交接包超过 40 MiB，请精简依赖后重新生成")
    return buf.getvalue()


def manifest(files, scene):
    need(
        len(scene["embedded"]) <= 100 and len(scene["weak"]) <= 100,
        "打包或弱引用记录超过 100 项",
    )
    extras = files.keys() - LINKS.keys()
    need(
        extras <= OPTIONAL
        and LINKS.keys() <= files.keys()
        and not {"label.ttf", "label.otf"} <= extras,
        "工程来源或脚本缺失，或混入未知资源",
    )
    graph = {**LINKS, ROOT: [*LINKS[ROOT], *sorted(extras)]}
    graph.update({key: [] for key in sorted(extras)})
    assets = []
    for name, links in graph.items():
        # Original display names remain in scene.json. IDs here are path-safe,
        # stable references to the embedded and advisory inventory of that scene.
        def refs(key, name=name):
            return (
                [f"{key}/{n:04d}" for n in range(len(scene[key]))]
                if name == ROOT
                else []
            )

        assets.append(
            {
                "id": name,
                "sha256": digest(files[name]),
                "links": links,
                "weak": refs("weak"),
                "embedded": refs("embedded"),
            }
        )
    return encode({"root": ROOT, "assets": assets})


def read(raw, expected, backup=None):
    """Expected digest must come from the workbench DB or a separately trusted receipt."""
    files = members(raw)
    index = files.pop(INDEX, None)
    if index and callable(expected):
        expected = expected(digest(index))
    need(
        index and digest(index) == expected,
        "交接清单与可信回执不符，不能用包内声明替代原回执",
    )

    def unique(pairs):
        obj = dict(pairs)
        need(len(obj) == len(pairs), "交接清单存在重复键")
        return obj

    try:
        doc = json.loads(index, object_pairs_hook=unique)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("交接清单不可读") from exc
    candidates = None
    if backup is not None:
        candidates = members(backup)
        candidates.pop(INDEX, None)
    check = audit(doc, files, candidates)
    need(
        doc["root"] == ROOT
        and LINKS.keys() <= set(check["required"]) <= (LINKS.keys() | OPTIONAL)
        and not check["unreachable"],
        "交接清单不含完整原生工程",
    )
    fixed = []
    if backup is not None:
        fixed = check["recoverable"]
        files = recover(doc, files, candidates)
        check = audit(doc, files)
        need(check["ok"], "修复后复核失败")
    check["restored"] = fixed
    return files, check, index
