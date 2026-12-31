"""Attach local evidence to an existing project without starting the server."""

import argparse
import json
import sqlite3
import sys

from ..decision_local.events import ExistingWorkspace
from .cli import OrderError, _parse
from .evidence import record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision", type=int, required=True)
    parser.add_argument("--input", required=True)
    parser.add_argument("--preview", action="store_true", help="Force read-only trial")
    args = parser.parse_args(argv)
    try:
        with open(args.input, "rb") as source:
            body = _parse(source.read(900001), 900000)
        if args.preview:
            body["preview"] = True
        result = record(
            ExistingWorkspace(args.workspace), args.project, args.revision, body
        )
    except (OSError, sqlite3.Error, OrderError, ValueError, RecursionError) as exc:
        detail = (
            str(exc)
            if isinstance(exc, (ValueError, OrderError))
            and not isinstance(exc, UnicodeError)
            else "请核对本机工作区和输入文件"
        )
        print(json.dumps({"error": detail}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(
        json.dumps(
            {k: v for k, v in result.items() if k != "rules"}
            | {"epoch": result["rules"]["epoch"]},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
