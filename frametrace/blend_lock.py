"""Generate a data-only local dependency lock beside a trusted internal bundle.

python -m frametrace.blend_lock handoff.zip receipt.json --blender /path/to/blender
Never loads Blender or invokes any supplied executable. Compare two separately
recorded locks with --baseline lock.json. Binary, script and font equality are
useful prerequisites and cannot prove cross-device reproducibility.
"""

import argparse
import hashlib
import json
import platform
from pathlib import Path

from . import blend_bundle as bundle
from .production import need
from .receipts import strict
from .version import VERSION


def _hash(path):
    with Path(path).open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest()


def inventory(raw, receipt, blender):
    need(receipt["archive_sha256"] == bundle.digest(raw), "交接包和回执摘要不符")
    files, report, _ = bundle.read(raw, receipt["manifest_sha256"])
    need(report["ok"], "请先补齐缺件")
    versions = strict(files["versions.json"])
    scene = strict(files["scene.json"])
    worker = bundle.digest(files[bundle.WORKER])
    need(
        worker == versions["worker_sha256"]
        and versions["blender"] == scene["blender"] == receipt["blender"],
        "脚本或引擎版本不符",
    )
    need(Path(blender).is_file(), "请选择本机引擎文件")
    runtime = {
        "blender_binary": _hash(blender),
        "python": platform.python_version(),
        "frametrace": VERSION,
        "worker_sha256": _hash(Path(__file__).with_name("blend_worker.py")),
    }
    mismatch = [
        k
        for k in ("python", "frametrace", "worker_sha256")
        if runtime[k] != versions[k]
    ]
    fonts = {
        k: bundle.digest(v) for k, v in files.items() if k in ("label.ttf", "label.otf")
    }
    return {
        "schema": "ft-native-lock/1",
        "archive_sha256": receipt["archive_sha256"],
        "versions": versions,
        "runtime": runtime,
        "version_mismatch": mismatch,
        "fonts": fonts,
        "reported_fonts": scene["fonts"],
        "unresolved_links": scene["external"],
        "members": {
            name: bundle.digest(content) for name, content in sorted(files.items())
        },
        "permissions_to_review": sorted(
            set(receipt.get("source_hashes", []))
            | {bundle.digest(v) for v in files.values()}
        ),
        "independent_acceptance": False,
        "external_export": False,
    }


def compare(before, after):
    need(before["schema"] == after["schema"] == "ft-native-lock/1", "依赖锁版本不匹配")
    delta = [
        key
        for key in sorted(set(before) | set(after))
        if before.get(key) != after.get(key)
    ]
    return {
        "changed": delta,
        "candidate": not (
            delta or after["version_mismatch"] or after["unresolved_links"]
        ),
        "independent_acceptance": False,
        "rebuild_verified": False,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--blender", type=Path, required=True)
    parser.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    try:
        need(
            args.archive.stat().st_size <= bundle.LIMIT
            and args.receipt.stat().st_size <= 262144,
            "文件过大",
        )
        current = inventory(
            args.archive.read_bytes(), strict(args.receipt.read_bytes()), args.blender
        )
        if args.baseline:
            need(args.baseline.stat().st_size <= 4_000_000, "清单过大")
            current = compare(strict(args.baseline.read_bytes()), current)
    except (KeyError, TypeError, ValueError, OSError) as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(current, sort_keys=True, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
