"""Run one local tool or inspect a previously exported, separately pinned package."""

import argparse
import json
import sys
from pathlib import Path

from ..production_lab import core
from ..production_plus.flow import read_file
from ..production_plus.packages import write_new
from . import feature, registry
from .packages import MAX_DELIVERY, compare, create, verify


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    commands.add_parser("sample").add_argument("step", type=int)
    for verb in ("run", "lesson"):
        sub = commands.add_parser(verb)
        sub.add_argument("step", type=int)
        sub.add_argument("--input", required=True, type=Path)
        sub.add_argument("--out", required=True, type=Path)
    for verb in ("verify", "compare"):
        sub = commands.add_parser(verb)
        sub.add_argument("path", type=Path)
        sub.add_argument("--pin", required=True)
        if verb == "compare":
            sub.add_argument("after", type=Path)
            sub.add_argument("--after-pin", required=True)
        else:
            sub.add_argument("--rerun", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            result = [
                {
                    "step": n,
                    "title": t.title,
                    "target": t.target,
                    "group": t.describe()["group"],
                }
                for n, t in registry().items()
            ]
        elif args.command == "sample":
            result = feature(args.step).example
        elif args.command in ("verify", "compare"):
            original = (read_file(args.path, MAX_DELIVERY), args.pin)
            if args.command == "compare":
                result = compare(
                    original, (read_file(args.after, MAX_DELIVERY), args.after_pin)
                )
            else:
                result = verify(*original, rerun=args.rerun)
        else:
            data = core.parse(read_file(args.input, core.INPUT_LIMIT))
            raw, pin, report = create(
                feature(args.step), data, brief=args.command == "lesson"
            )
            result = verify(raw, pin)
            result["summary"] = report["summary"]
            write_new(args.out, raw)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, RuntimeError, KeyError, OSError, TypeError) as exc:
        print(
            str(exc)
            if isinstance(exc, ValueError)
            else "请检查原件、参数和输出位置，请勿覆盖已有文件",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
