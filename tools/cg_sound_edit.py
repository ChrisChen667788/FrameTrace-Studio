"""Edit multilingual narration records and propose new frame-locked dry previews."""

import argparse
import os
from pathlib import Path

from frametrace.advisor.cases_core import need
from frametrace.cg_sound_edit import journal, preview
from frametrace.storage_profile import storage_root
from tools.cg_cast import dump, load, read


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    apply = commands.add_parser("apply")
    apply.add_argument("db", type=Path)
    apply.add_argument("edits", type=Path)
    export = commands.add_parser("history")
    make = commands.add_parser("preview")
    for cmd in (make, export):
        cmd.add_argument("db", type=Path)
        cmd.add_argument("out", type=Path)
    make.add_argument("--audio", type=Path, required=True)
    make.add_argument("--layout", type=Path, required=True)
    make.add_argument("--old", type=Path)
    make.add_argument("--review", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    root = storage_root()
    for p in (args.db, getattr(args, "out", None)):
        if p and (
            p.is_symlink() or root and root / "projects" not in p.resolve().parents
        ):
            parser.error("请使用工作盘项目目录")
    need(args.db.suffix == ".sqlite", "使用独立 .sqlite 改稿库")
    if args.action == "apply":
        state = journal(args.db, load(args.edits, 1_000_000))
        print("已记录改稿", len(state["history"]))
        return
    state = journal(args.db)
    need(not args.out.exists(), "请使用新输出位置")
    if args.action == "history":
        dump(args.out, state)
        return
    report, files = preview(
        state["lines"],
        args.audio,
        load(args.layout, 2_000_000),
        read(args.old, 1_000_000) if args.old else None,
        load(args.review) if args.review else None,
    )
    args.out.mkdir(mode=0o700)
    for k, data in files.items():
        dump(args.out / k, data)
    dump(args.out / "report.json", report)
    print(report["state"], report["proposal"])


if __name__ == "__main__":
    main()
