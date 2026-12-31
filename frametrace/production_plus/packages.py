"""Reproducible local containers for either catalogue. Never round-trip JSON through JS."""

from __future__ import annotations

import io
import re
import stat
import zipfile
import zlib
from pathlib import Path

from ..production_lab import core
from . import feature, revision

MAX_BYTES = core.FILE_LIMIT + core.INPUT_LIMIT + core.DATA_LIMIT + 2 * core.MIB


def catalog_for(step):
    if type(step) is not int:
        raise ValueError("任务编号必须是整数")
    if step < 251:
        core.feature(step)
        return core.revision()
    feature(step)
    return revision()


def bundle(inputs, report, files):
    payload = {
        "input.json": core.encode(inputs, core.INPUT_LIMIT),
        "result.json": core.encode(report, core.DATA_LIMIT + 256),
        **files,
    }
    manifest = core.encode(
        {
            "format": "frametrace.lab.1",
            "step": report["step"],
            "catalog": report["catalog"],
            "independent_acceptance": False,
            "files": {
                k: {"size": len(v), "sha256": core.sha(v)} for k, v in payload.items()
            },
        }
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(
        buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=3
    ) as z:
        for name, raw in sorted({**payload, "manifest.json": manifest}.items()):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.external_attr = (stat.S_IFREG | 0o600) << 16
            z.writestr(entry, raw, compress_type=zipfile.ZIP_DEFLATED, compresslevel=3)
    return buf.getvalue(), core.sha(manifest)


def check(ok):
    if not ok:
        raise ValueError("复演包不完整、摘要不符或包含不支持的文件")


def verify(raw, pin):
    """Verify in memory. Never extract user-supplied filenames to disk."""
    check(
        len(raw) <= MAX_BYTES and type(pin) is str and re.fullmatch("[0-9a-f]{64}", pin)
    )
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            items = z.infolist()
            names = {i.filename for i in items}
            check(len(names) == len(items) and 3 <= len(names) <= 103)
            check({"input.json", "result.json", "manifest.json"} <= names)
            check(sum(i.file_size for i in items) <= MAX_BYTES)
            for i in items:
                check(
                    i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                    and not i.flag_bits & 1
                    and not stat.S_ISLNK(i.external_attr >> 16)
                    and re.fullmatch(
                        r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,96}\.[a-zA-Z0-9]{1,12}",
                        i.filename,
                    )
                    and i.orig_filename == i.filename
                )
            raw_manifest = z.read("manifest.json")
            check(core.sha(raw_manifest) == pin)
            manifest = core.parse(raw_manifest, core.MIB)
            payload = {k: z.read(k) for k in names - {"manifest.json"}}
        check(
            manifest["format"] == "frametrace.lab.1"
            and manifest["independent_acceptance"] is False
        )
        check(
            manifest["files"]
            == {k: {"size": len(v), "sha256": core.sha(v)} for k, v in payload.items()}
        )
        source = payload.pop("input.json")
        inputs = core.parse(source, core.INPUT_LIMIT)
        result = core.parse(payload.pop("result.json"), core.DATA_LIMIT + 256)
        result_hash = result.pop("result_sha256")
        check(core.sha(core.encode(result)) == result_hash)
        step = result["step"]
        check(
            type(step) is int
            and step == manifest["step"]
            and type(manifest["step"]) is int
        )
        check(
            result["catalog"] == manifest["catalog"]
            and result["scope"] == "local"
            and result["independent_acceptance"] is False
            and result["published"] is False
        )
        check(result["input_sha256"] == core.sha(source))
        check(
            sorted(core.checked_files(payload), key=lambda r: r["name"])
            == sorted(result["files"], key=lambda r: r["name"])
        )
        current = catalog_for(step) == manifest["catalog"]
        if current:
            task = (feature if step >= 251 else core.feature)(step)
            check(core.validate(task, inputs) == result["input_sha256"])
            check(result["title"] == task.title and result["target"] == task.target)
        return {
            "step": step,
            "catalog": result["catalog"],
            "summary": result["summary"],
            "input_sha256": result["input_sha256"],
            "result_sha256": result_hash,
            "catalog_matches": current,
            "files_verified": len(payload) + 2,
            "manifest_sha256": pin,
            "sha256": core.sha(raw),
            "independent_acceptance": False,
        }
    except (
        zipfile.BadZipFile,
        RuntimeError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        EOFError,
        zlib.error,
    ) as err:
        raise ValueError("无法校验复演包") from err


def write_new(path: Path, raw: bytes):
    with path.open("xb") as f:
        f.write(raw)
