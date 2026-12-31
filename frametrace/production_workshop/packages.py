"""Read workshops in memory. Never extract caller-specified paths or launch source files."""

from __future__ import annotations

import io
import re
import stat
import zipfile
import zlib

from ..production_lab import core
from ..production_plus.packages import MAX_BYTES, bundle
from . import execute, feature, revision
from .briefs import SCENES

MAX_DELIVERY = MAX_BYTES + 2 * core.MIB


def require(ok):
    if not ok:
        raise ValueError("材料不完整、格式异常或与留存指纹不符")


def unpack(raw, limit):
    require(type(raw) is bytes and len(raw) <= limit)
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as source:
            entries = source.infolist()
            require(
                1 <= len(entries) <= 104 and sum(f.file_size for f in entries) <= limit
            )
            result = {}
            for f in entries:
                require(
                    f.orig_filename == f.filename
                    and f.filename not in result
                    and re.fullmatch(
                        r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,96}\.[a-zA-Z0-9]{1,12}",
                        f.filename,
                    )
                    and not stat.S_ISLNK(f.external_attr >> 16)
                    and not f.flag_bits & 1
                    and f.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                )
                result[f.filename] = source.read(f)
        return result
    except (
        RuntimeError,
        zipfile.BadZipFile,
        OSError,
        zlib.error,
        NotImplementedError,
        EOFError,
    ) as e:
        raise ValueError("无法读取复演资料") from e


def lesson(source, pin, result, files):
    step = result["step"]
    if step not in SCENES:
        raise ValueError("该项没有讲解模板")
    payload = {
        key: files[key] for key in ("brief.json", "brief.svg", "brief.srt", "brief.txt")
    }
    payload["case.zip"] = source
    index = core.encode(
        {
            "format": "frametrace.workshop.lesson.1",
            "case_pin": pin,
            "step": step,
            "result_sha256": result["result_sha256"],
            "files": {k: core.sha(v) for k, v in payload.items()},
            "independent_acceptance": False,
            "published": False,
        }
    )
    payload["index.json"] = index
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as target:
        for name, v in sorted(payload.items()):
            target.writestr(zipfile.ZipInfo(name), v)
    require(len(buf.getvalue()) <= MAX_DELIVERY)
    return buf.getvalue(), core.sha(index)


def create(task, inputs, *, brief=False):
    report, files = execute(task, inputs)
    raw, pin = bundle(inputs, report, files)
    if brief:
        raw, pin = lesson(raw, pin, report, files)
    return raw, pin, report


def read(raw, pin):
    """Verify exact manifests and provenance without evaluating any model."""
    require(type(pin) is str and re.fullmatch("[0-9a-f]{64}", pin))
    files = unpack(raw, MAX_DELIVERY)
    if "index.json" in files:
        require(core.sha(files["index.json"]) == pin and "case.zip" in files)
        meta = core.parse(files["index.json"])
        require(type(meta) is dict and type(meta.get("case_pin")) is str)
        inner = files["case.zip"]
        inputs, report, attachments = _case(unpack(inner, MAX_BYTES), meta["case_pin"])
        require(
            all(
                k in attachments
                for k in ("brief.json", "brief.svg", "brief.srt", "brief.txt")
            )
        )
        canonical, _ = lesson(inner, meta["case_pin"], report, attachments)
        require(files == unpack(canonical, MAX_DELIVERY))
        return inputs, report, attachments, "lesson"
    return *_case(files, pin), "case"


def _case(files, pin):
    require({"input.json", "result.json", "manifest.json"} <= files.keys())
    manifest = files.pop("manifest.json")
    require(core.sha(manifest) == pin)
    source_bytes = files.pop("input.json")
    report_bytes = files.pop("result.json")
    inputs = core.parse(source_bytes)
    report = core.parse(report_bytes, core.DATA_LIMIT + 256)
    require(
        core.encode(inputs, core.INPUT_LIMIT) == source_bytes
        and core.encode(report, core.DATA_LIMIT + 256) == report_bytes
    )
    require(
        type(report) is dict
        and report.get("scope") == "local"
        and report.get("independent_acceptance") is False
        and report.get("published") is False
    )
    task = feature(report.get("step"))
    source = core.sha(core.encode(inputs, core.INPUT_LIMIT))
    require(source == report.get("input_sha256") and type(report.get("catalog")) is str)
    if report["catalog"] == revision():
        require(
            core.validate(task, inputs) == source
            and report.get("title") == task.title
            and report.get("target") == task.target
        )
    unsigned = {k: v for k, v in report.items() if k != "result_sha256"}
    require(core.sha(core.encode(unsigned)) == report.get("result_sha256"))
    require(
        type(report.get("files")) is list
        and all(type(f) is dict and type(f.get("name")) is str for f in report["files"])
    )
    require(
        core.checked_files(dict(sorted(files.items())))
        == sorted(report["files"], key=lambda f: f["name"])
    )
    # Manifest binds the canonical input/report bytes as well as every attachment.
    _, expected = bundle(inputs, report, files)
    require(pin == expected)
    return inputs, report, files


def verify(raw, pin, *, rerun=False):
    inputs, report, files, kind = read(raw, pin)
    same = report["catalog"] == revision()
    if rerun:
        if not same:
            raise ValueError("原件目录已经变更，不能按本版本复算")
        current, artifacts = execute(feature(report["step"]), inputs)
        require(current == report and files == artifacts)
    return {
        "step": report["step"],
        "kind": kind,
        "catalog_matches": same,
        "files_verified": len(files) + 2,
        "pin": pin,
        "result_sha256": report["result_sha256"],
        "recomputed": rerun,
        "independent_acceptance": False,
        "published": False,
    }


def compare(before, after):
    """Report changed values and affected artifacts, without echoing private material."""
    ia, a, fa, _ = read(*before)
    ib, b, fb, _ = read(*after)
    if a["step"] != b["step"] or a["catalog"] != b["catalog"]:
        raise ValueError("只能比较同一工具同一版目录的两次运行")

    def delta(x, y):
        return sorted(
            k
            for k in x.keys() | y.keys()
            if k not in x or k not in y or core.encode(x[k]) != core.encode(y[k])
        )

    return {
        "step": a["step"],
        "inputs": delta(ia, ib),
        "outputs": delta(a["data"], b["data"]),
        "artifacts": sorted(k for k in fa.keys() | fb.keys() if fa.get(k) != fb.get(k)),
        "independent_acceptance": False,
    }
