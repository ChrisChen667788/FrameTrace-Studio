"""Explicitly local command line. No server file access, network or distribution."""

import argparse
import json
import subprocess
import sys
import wave
import zipfile
from pathlib import Path

from ..power_review.common import binary, pixels
from . import run
from .exchange import pack, remux, reopen
from .local import inspect, local_file, read_json, save, stage
from .recut import recut
from .rig import bake
from .visual import layer_task


def dispatch(a):
    if a.command == "recut":
        return recut(a.folder, a.replacement, a.start, a.output)
    if a.command == "inspect":
        return inspect(a.movie, read_json(a.plan), a.output, a.reference)
    if a.command == "remux":
        return remux(a.plate, a.mix, a.output, a.expected)
    if a.command == "camera":
        return bake(a.blend, read_json(a.plan), a.output, a.blender)
    if a.command == "pack":
        return pack(
            a.folder,
            read_json(a.plan),
            a.role,
            a.contract,
            a.output,
            trusted_native=a.trusted_native,
        )
    if a.command == "reopen":
        return reopen(
            a.archive,
            a.sha256,
            a.role,
            a.contract,
            a.output,
            read_json(a.plan),
            trusted_native=a.trusted_native,
        )
    data = json.loads(local_file(a.plan, 32_000_000).read_bytes())
    if a.command == "task":
        token, box, _ = layer_task(data, pixels(binary(data["base"])))
        return {"task": token, "protect": box}
    review = run(62, data)
    with stage(a.output) as tmp:
        for file in review.pop("artifacts"):
            (tmp / file["name"]).write_bytes(binary(file["base64"], 10_000_000))
        save(tmp / "layers-review.json", review)
    return review


def main(argv=None):
    p = argparse.ArgumentParser(description="在本机复核原件并写入新目录，始终保留原件")
    commands = p.add_subparsers(dest="command", required=True)
    for name, paths, label in [
        ("recut", "folder replacement output", "按原切点替换完整静音镜头并核对镜外帧"),
        ("inspect", "movie plan output", "按合同逐帧扫描并拆出复听 WAV"),
        ("remux", "plate mix output", "从等长静音画面与 PCM24 混音复建 MOV"),
        ("camera", "blend plan output", "从可信 Blender 原件生成机位并独立复开测量"),
        ("task", "plan", "按底图、锁区和遮罩取得三家共用任务摘要"),
        ("layers", "plan output", "按三家同题盲评导出可编辑图层"),
        ("pack", "folder plan output", "按接收人和合同裁剪交付包"),
        ("reopen", "archive plan output", "按独立摘要及现行授权离线复开"),
    ]:
        sub = commands.add_parser(name, help=label)
        for key in paths.split():
            sub.add_argument(key, type=Path)
        if name in ("pack", "reopen"):
            sub.add_argument(
                "--trusted-native",
                help="已独立核准的可信 .blend 文件 SHA-256，允许 Blender 离线打开",
            )
            sub.add_argument(
                "--role", choices=("viewer", "editor", "auditor"), required=True
            )
            sub.add_argument(
                "--contract",
                choices=("watch", "edit", "rebuild", "cost"),
                required=True,
            )
        if name == "camera":
            sub.add_argument("--blender", default="blender")
        if name == "recut":
            sub.add_argument("--start", type=int, required=True)
        if name == "inspect":
            sub.add_argument("--reference", type=Path)
        if name == "remux":
            sub.add_argument("--expected", type=Path)
        if name == "reopen":
            sub.add_argument("--sha256", required=True)
    args = p.parse_args(argv)
    try:
        report = dispatch(args)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        ArithmeticError,
        EOFError,
        OSError,
        RuntimeError,
        subprocess.SubprocessError,
        zipfile.BadZipFile,
        wave.Error,
    ) as exc:
        reason = (
            str(exc)
            if isinstance(exc, ValueError)
            else f"检查字段、原件或本机工具 ({type(exc).__name__})"
        )
        print(
            json.dumps({"state": "blocked", "error": reason}, ensure_ascii=False),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(report, ensure_ascii=False, allow_nan=False))
    return 2 if report.get("issues") else 0


if __name__ == "__main__":
    sys.exit(main())
