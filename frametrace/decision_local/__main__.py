"""Local JSON work orders. No server startup, implicit workspace or provider client."""

import argparse
import json
import sqlite3
import subprocess
import sys
import wave
from pathlib import Path

from ..advisor.cli import OrderError, _parse


def run(argv):
    parser = argparse.ArgumentParser(
        description="镜证本机纠偏、术语预听、单句同步与离线迁移"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in (
        "plan",
        "preferences",
        "events",
        "listen",
        "review",
        "review-status",
        "retime",
        "onset-pack",
        "onset-check",
        "export",
        "preview",
        "restore",
        "rollback",
        "plugin-pack",
        "plugin-run",
    ):
        p = commands.add_parser(name)
        if name == "review-status":
            p.add_argument("--source", required=True, type=Path)
            p.add_argument("--expected", required=True, help="独立保存的预听清单摘要")
            continue
        if name in ("onset-pack", "onset-check"):
            p.add_argument("--source", required=True, type=Path)
            p.add_argument("--also", type=Path, help="相同音轨的第二种帧率")
            if name == "onset-pack":
                p.add_argument("--output", required=True, type=Path)
            else:
                p.add_argument("--packet", required=True, type=Path)
                p.add_argument("--input", required=True, type=Path)
            continue
        if name in ("plugin-pack", "plugin-run"):
            p.add_argument("--output", required=True, type=Path)
            if name == "plugin-pack":
                p.add_argument("--version", type=int, choices=(1, 2), required=True)
            else:
                p.add_argument("--source", required=True, type=Path)
                p.add_argument("--expected", required=True)
                p.add_argument("--plugin-pin", required=True)
                p.add_argument("--host", type=int, required=True)
            continue
        if name not in ("preview", "restore", "rollback"):
            p.add_argument("--input", type=Path, help="UTF-8 JSON，默认标准输入")
        if name in ("plan", "preferences", "events"):
            p.add_argument("--workspace", required=True, type=Path)
            p.add_argument("--project", required=True)
            p.add_argument("--revision", required=True, type=int)
        if name in ("retime", "export", "preview", "restore", "rollback", "review"):
            p.add_argument("--source", required=True, type=Path)
        if name in ("retime", "export", "preview", "restore", "rollback", "listen"):
            p.add_argument("--output", required=True, type=Path)
        if name == "retime":
            p.add_argument("--model", required=True, type=Path)
        if name in ("preview", "restore", "rollback"):
            p.add_argument("--host", required=True, type=int)
            p.add_argument("--plugin-pin", help="显式核准分镜插件 SHA-256，预演只检查")
            p.add_argument("--expected", required=name != "preview")
            p.add_argument("--previous", required=name == "rollback")
            if name == "preview":
                p.add_argument(
                    "--rollback",
                    action="store_true",
                    help="检查回退来源和当前安装，不切换目录",
                )
    args = parser.parse_args(argv)
    name = args.command
    if hasattr(args, "input"):
        if args.input:
            with args.input.open("rb") as stream:
                raw = stream.read(900001)
        else:
            raw = sys.stdin.buffer.read(900001)
        body = _parse(raw, 900000)
    if name in ("plan", "preferences", "events"):
        from .events import workspace

        return workspace(name, args.workspace, args.project, args.revision, body)
    if name == "retime":
        from .retime import retime

        return retime(body, args.source, args.model, args.output)
    if name in ("onset-pack", "onset-check"):
        from .onsets import compare, prepare

        if name == "onset-pack":
            return prepare(args.source, args.output, also=args.also)
        return compare(args.source, args.packet, body, also=args.also)
    if name == "review-status":
        from .listen import status

        return status(args.source, args.expected)
    if name in ("listen", "review"):
        from .listen import listen, review

        return (
            listen(body, args.output) if name == "listen" else review(args.source, body)
        )
    if name == "plugin-pack":
        from .plugin_package import pack

        return pack(args.version, args.output)
    from .migration import export, install, run_plugin

    if name == "plugin-run":
        return run_plugin(
            args.source,
            args.output,
            args.host,
            expected=args.expected,
            plugin_pin=args.plugin_pin,
        )

    if name == "export":
        return export(args.source, args.output, body)
    return install(
        args.source,
        args.output,
        args.host,
        apply=name != "preview",
        expected=getattr(args, "expected", None),
        previous=getattr(args, "previous", None),
        rollback=name == "rollback" or getattr(args, "rollback", False),
        plugin_pin=args.plugin_pin,
    )


def main(argv=None):
    try:
        result = run(argv)
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return (
            3
            if result.get("issues")
            or result.get("unresolved")
            or result.get("status") in ("ask", "blocked", "needs_input")
            or result.get("passed") is False
            else 0
        )
    except (OrderError, ValueError) as exc:
        print(
            str(exc)
            if type(exc) in (OrderError, ValueError)
            else "请检查工作单及工程数据",
            file=sys.stderr,
        )
    except (
        OSError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        EOFError,
        OverflowError,
        RecursionError,
        sqlite3.Error,
        subprocess.SubprocessError,
        wave.Error,
    ):
        print("未完成，请核对字段、工作区、媒体工具和路径", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
