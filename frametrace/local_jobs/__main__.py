"""Standalone trusted-local entry point. No paths or job handlers are exposed to the web service."""

import argparse
import http.client
import json
import os
import sqlite3
import sys
import time
import wave
from contextlib import closing
from pathlib import Path

from PIL import Image
from pypdf.errors import PyPdfError

from . import Queue, initialize, pages, transfer
from .storage import AREAS


def parser():
    root = argparse.ArgumentParser(description="镜证离线项目队列")
    root.add_argument("--root", type=Path, required=True, help="独立项目目录")
    commands = root.add_subparsers(dest="cmd", required=True)
    init = commands.add_parser("init", help="初始化新项目，不覆盖已有目录")
    for area in AREAS:
        init.add_argument("--" + area, type=Path, help="现有可信挂载目录")
    submit = commands.add_parser("submit", help="分页 PDF 或制作 PNG/JPEG 推镜视频")
    submit.add_argument("source", type=Path)
    submit.add_argument("--series", required=True)
    submit.add_argument(
        "--approved", required=True, action="store_true", help="仅授权本机执行"
    )
    submit.add_argument(
        "--lane", choices=["diagnostic", "production"], default="production"
    )
    submit.add_argument("--revision", type=int, default=1)
    submit.add_argument("--prefs", default="default")
    submit.add_argument("--after", action="append", default=[])
    submit.add_argument("--local", help="首日当地时间，YYYY-MM-DD HH:MM")
    submit.add_argument("--zone", default="UTC")
    submit.add_argument("--fold", type=int, default=0)
    submit.add_argument("--days", type=int, default=1)
    submit.add_argument("--ttl", type=int, default=86400)
    submit.add_argument(
        "--supersedes", help="原批次 ID。提交更高修订，并撤回原批次及其下游"
    )
    for key in ("input_url", "object", "output_url", "retention"):
        submit.add_argument("--" + key.replace("_", "-") + "-ttl", type=int)
    submit.add_argument("--width", type=int, default=1280)
    submit.add_argument("--height", type=int, default=720)
    submit.add_argument("--count", type=int, default=50)
    submit.add_argument("--fps", type=int, default=25)
    submit.add_argument("--audio", type=Path)
    submit.add_argument(
        "--reference", dest="references", action="append", type=int, default=[]
    )
    worker = commands.add_parser(
        "worker", help="本机 CPU 工作进程，默认排空到期任务后退出"
    )
    worker.add_argument("--node", default="local-" + str(os.getpid()))
    worker.add_argument("--limit", type=int, default=0)
    worker.add_argument("--ttl", type=int, default=180)
    worker.add_argument("--timeout", type=int, default=120)
    worker.add_argument(
        "--watch", action="store_true", help="前台持续轮询，Ctrl+C 停止"
    )
    dispatch = commands.add_parser("dispatch", help="将一帧及源图交给已授权的离线节点")
    dispatch.add_argument("batch")
    dispatch.add_argument("target", type=Path)
    dispatch.add_argument("--node", required=True)
    dispatch.add_argument("--approved", action="store_true", required=True)
    dispatch.add_argument("--ttl", type=int, default=600)
    collect = commands.add_parser("collect", help="接收离线节点回片")
    collect.add_argument("receipt", type=Path)
    commands.add_parser("list", help="列出项目批次")
    diag = commands.add_parser("diagnostics")
    diag.add_argument("op", choices=["pause", "resume"])
    for key in ("estimate", "pages", "transfer", "status", "control", "renew"):
        cmd = commands.add_parser(key)
        cmd.add_argument("batch")
        if key == "status":
            cmd.add_argument("--trace", action="store_true")
        if key == "control":
            cmd.add_argument("op", choices=["pause", "resume", "cancel", "revoke"])
        if key == "renew":
            cmd.add_argument("key", choices=["input_url", "output_url"])
            cmd.add_argument("--seconds", type=int, required=True)
            cmd.add_argument("--source", required=True)
            cmd.add_argument("--revision", type=int, required=True)
            cmd.add_argument("--prefs", required=True)
        if key == "transfer":
            cmd.add_argument("action", choices=["send", "fetch"])
            cmd.add_argument("--approved", action="store_true", required=True)
            cmd.add_argument(
                "--network", action="store_true", help="仅本次允许按清单访问地址"
            )
            cmd.add_argument("--mapping", type=Path)
            cmd.add_argument("--limit", type=int, default=0)
    return root


def run(args):
    root = args.pop("root")
    cmd = args.pop("cmd")
    if cmd == "init":
        return initialize(root, **{k: v for k, v in args.items() if v})
    with closing(Queue(root)) as q:
        if cmd == "submit":
            args["expires"] = {
                k[:-4]: args.pop(k)
                for k in list(args)
                if k.endswith("_ttl") and args[k] is not None
            }
            args = {k: v for k, v in args.items() if not k.endswith("_ttl")}
        if cmd in ("dispatch", "collect"):
            from .relay import collect, dispatch

            return (dispatch if cmd == "dispatch" else collect)(q, **args)
        if cmd == "list":
            return [
                dict(row)
                for row in q.db.execute(
                    "SELECT id,series,state,lane,due FROM batches ORDER BY due,rowid"
                )
            ]
        if cmd == "diagnostics":
            q.diagnostics(args["op"] == "resume")
            return {"diagnostics": q._enabled()}
        if cmd == "worker":
            watch = args.pop("watch")
            while True:
                result = q.work(**args)
                if not watch:
                    return result
                if result["processed"]:
                    print(json.dumps(result), flush=True)
                time.sleep(1)
        if cmd == "pages":
            return pages(q, **args)
        if cmd == "transfer":
            if args["mapping"]:
                args["mapping"] = json.loads(args["mapping"].read_text())
            return transfer(q, **args)
        if cmd == "control":
            q.control(**args)
            return q.status(args["batch"])["state"]
        return {
            "estimate": q.estimate,
            "submit": q.submit,
            "status": q.status,
            "renew": q.renew,
        }[cmd](**args)


def main():
    args = parser().parse_args()
    try:
        result = run(vars(args))
        print(json.dumps(result, ensure_ascii=False))
        if isinstance(result, dict) and (result.get("failed") or result.get("held")):
            return 1
        return 0
    except KeyboardInterrupt:
        return 130
    except (
        ValueError,
        OSError,
        TypeError,
        LookupError,
        sqlite3.Error,
        http.client.HTTPException,
        wave.Error,
        PyPdfError,
        Image.DecompressionBombError,
    ) as e:
        # URLs, file names and input text may occur in third-party exceptions.
        text = (
            str(e)
            if type(e) in (ValueError, PermissionError)
            and not getattr(args, "network", False)
            and not getattr(e, "filename", None)
            else "检查挂载、输入、授权及回执"
        )
        print(
            json.dumps({"error": type(e).__name__, "reason": text}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
