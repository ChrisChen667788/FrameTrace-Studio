"""Offline CLI for individual cases and linked runs."""

import argparse
import json
import sys
from pathlib import Path

from ..production_lab import core
from . import registry
from .flow import MAX_INPUT, operation, read_file, run_flow, verify_flow
from .packages import bundle, verify, write_new


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("sample").add_argument("step", type=int)
    from .recipes import RECIPES, example, make

    recipe = sub.add_parser("recipe")
    recipe.add_argument("key", choices=sorted(RECIPES))
    recipe.add_argument("--input", type=Path)
    for verb in ("run", "flow"):
        cmd = sub.add_parser(verb)
        if verb == "run":
            cmd.add_argument("step", type=int)
        cmd.add_argument("--input", type=Path, required=True)
        cmd.add_argument("--out", type=Path, required=True)
    check = sub.add_parser("verify")
    check.add_argument("path", type=Path)
    check.add_argument("--pin", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            value = [
                {k: f.describe()[k] for k in ("step", "target", "title", "group")}
                for f in registry().values()
            ]
        elif args.command == "recipe":
            inputs = (
                core.parse(read_file(args.input, core.INPUT_LIMIT))
                if args.input
                else example(args.key)["inputs"]
            )
            value = make(args.key, inputs)
        elif args.command == "sample":
            value = operation(args.step)[0].example
        elif args.command == "verify":
            value = (
                verify_flow(args.path, args.pin)
                if args.path.is_dir()
                else verify(read_file(args.path), args.pin)
            )
        elif args.command == "flow":
            value = run_flow(
                core.parse(read_file(args.input, MAX_INPUT), MAX_INPUT), args.out
            )
        else:
            task, run = operation(args.step)
            inputs = core.parse(read_file(args.input, core.INPUT_LIMIT))
            report, files = run(task, inputs)
            raw, pin = bundle(inputs, report, files)
            value = verify(raw, pin)
            value["summary"] = report["summary"]
            write_new(args.out, raw)
        print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except (
        KeyError,
        TypeError,
        OSError,
        AttributeError,
        ValueError,
        RuntimeError,
    ) as err:
        print(
            str(err)
            if isinstance(err, ValueError)
            else "请检查输入、目录和输出位置，不覆盖已有文件",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
