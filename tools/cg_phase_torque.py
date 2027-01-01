"""Offline #577 wall-torque cross-check. Original caches and schemas stay untouched."""

import argparse
import json
from pathlib import Path

from frametrace.cg_field import require
from frametrace.cg_phase_assembly import read as audit_read
from frametrace.cg_phase_torque import by_region, report
from frametrace.cg_refine import digest
from frametrace.storage_profile import storage_root
from tools.cg_refine import read, write


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("run", "verify"))
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--regions", type=Path, help="Optional separate per-region totals")
    args = p.parse_args(argv)
    root = storage_root()
    out = args.dest.absolute()
    if out.resolve() != out or (root and root / "projects" not in out.parents):
        p.error("使用独立外盘项目")
    regional = args.regions.absolute() if args.regions else None
    if regional:
        require(
            regional != out
            and regional.parent == out.parent
            and regional.resolve() == regional,
            "分区文件需与报告同目录且路径独立",
        )
        if args.action == "run":
            require(not regional.exists(), "禁止覆盖旧分区数据")
    if args.action == "run":
        require(not out.exists(), "禁止覆盖原件")
    doc = report(read(args.source))
    if args.action == "run":
        require(
            len(
                json.dumps(
                    doc, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                ).encode()
            )
            <= 64 * 1024**2,
            "计算报告过大，请缩短时窗",
        )
        write(out, doc)
    require(digest(doc) == digest(audit_read(out)), "力矩报告与独立复算不一致")
    if regional:
        totals = by_region(doc)
        if args.action == "run":
            write(regional, totals)
        require(digest(totals) == digest(read(regional)), "力矩分区报告与复算不一致")
    print(json.dumps(doc["summaries"], allow_nan=False))


if __name__ == "__main__":
    main()
