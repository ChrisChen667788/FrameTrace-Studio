"""Single-process CPU replay of a saved CG solver case and its numerical work."""

import argparse
import json
from pathlib import Path

from frametrace.cg_field import require
from frametrace.cg_refine import digest
from frametrace.cg_refine_energy import replay
from frametrace.storage_profile import storage_root
from tools.cg_refine import read, write


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("report", "verify"))
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args(argv)
    root = storage_root()
    if root and root / "projects" not in args.dest.resolve().parents:
        parser.error("使用外盘独立工程目录")
    if args.action == "report":
        require(not args.dest.exists(), "已有结果，请换文件名")
    report = replay(read(args.source))
    if args.action == "report":
        write(args.dest, report)
    require(digest(read(args.dest)) == digest(report), "逐步功与复算结果不一致")
    print(json.dumps(report["samples"][-1], ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
