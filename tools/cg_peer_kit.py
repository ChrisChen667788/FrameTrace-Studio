"""Package only the offline receiver, owned assembly and its pinned caches."""

import argparse
import json
import zipfile
from pathlib import Path

from frametrace.cg_field import require
from frametrace.cg_render import RESERVE, checked_volume, guard
from frametrace.fusion import sha
from tools import cg_dispatch as d
from tools.cg_peer import FILES

START = """#!/bin/sh
set -eu
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1
B="${BLENDER:-/Applications/Blender.app/Contents/MacOS/Blender}"
if ! test -x "$B"; then B=blender; fi
exec "$B" -b --factory-startup --disable-autoexec --offline-mode -noaudio -t 1 --python-exit-code 2 -P "$PWD/tools/cg_peer.py"
"""
WIN = r"""@echo off
setlocal
cd /d "%~dp0"
set "PYTHONDONTWRITEBYTECODE=1"
if not defined BLENDER set "BLENDER=%ProgramFiles%\Blender Foundation\Blender 5.3\blender.exe"
if not exist "%BLENDER%" set "BLENDER=blender.exe"
"%BLENDER%" -b --factory-startup --disable-autoexec --offline-mode -noaudio -t 1 --python-exit-code 2 -P "%CD%\tools\cg_peer.py"
if errorlevel 1 (echo Failed. Check the messages above. & pause & exit /b 1)
echo Done. Return the RETURN folder privately.
pause
"""
GUIDE = """镜证 · 第二台设备单帧复开
这是私有测试包，含工程和物理输入。仅在授权设备离线使用，禁止公开。
核对来自发件端的整包 SHA-256，再完整解压到有写权限的外盘目录。
使用 Blender 5.3，至少预留外盘 5 GiB、系统盘 3 GiB。无需安装 Python 库。
macOS 在解压目录打开终端，执行 sh run.command 。Windows 在解压目录执行 run.cmd 。
Linux 用 BLENDER=/实际位置/blender sh run.command 。不要关闭系统安全保护。
执行一次会生成 RETURN 文件夹。请将整个 RETURN 放在约定的私有接手位置，
另行核对 result.sha256 并说明运行设备、实际重开耗时及遇到的问题。无需发设备序列号或凭据。
不要回传原工程、控制台日志或本机配置。重试时请重新解压到新的空目录。
回执只证明试帧。派工超期需另行核对并重新派工。请勿将两台机器同时写入同一调度库。
"""


def build(source, pin, dest):
    spec, t = d.unpack(source, pin)
    d.checked_source(source, spec)
    repo = Path(__file__).resolve().parents[1]
    paths = {
        key: (repo if key.startswith(("tools/", "frametrace/")) else source) / key
        for key in FILES
    }
    for name, path in paths.items():
        if name == "frametrace/__init__.py":
            require(
                path.read_bytes() == b"" and not path.is_symlink(),
                "Unexpected package initialiser",
            )
        else:
            d.file(path)
    require(
        dest.suffix == ".zip"
        and dest.parent.resolve(strict=True) == dest.parent
        and not dest.is_symlink(),
        "请选择新 ZIP 路径",
    )
    guard(
        dest.parent,
        RESERVE + sum(x.stat().st_size for x in paths.values()) * 2,
        dest.parent.stat().st_dev,
    )
    files = {name: sha(path) for name, path in paths.items()}
    with zipfile.ZipFile(
        dest, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=2
    ) as z:
        for name, p in paths.items():
            z.write(p, name)
        z.writestr(
            "bundle.json", json.dumps({"files": files, "pin": pin}, ensure_ascii=False)
        )
        z.writestr("README.txt", GUIDE)
        z.writestr("run.cmd", WIN.replace("\n", "\r\n"))
        z.writestr("run.command", START)
    with zipfile.ZipFile(dest) as z:
        import hashlib

        for name, h in files.items():
            with z.open(name) as f:
                require(
                    hashlib.file_digest(f, "sha256").hexdigest() == h, "传输包回读失败"
                )
    d.checked_source(source, spec)
    require(d.unpack(source, pin) == (spec, t), "派工已改变")
    return {
        "frame": t["first"],
        "bytes": dest.stat().st_size,
        "sha256": sha(dest),
        "signed_off": False,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--pin", required=True)
    a = p.parse_args()
    root = checked_volume()
    require(
        not root
        or all(root / "projects" in x.resolve().parents for x in (a.source, a.dest)),
        "只在外盘项目下生成交接包",
    )
    print(json.dumps(build(a.source, a.pin, a.dest)))


if __name__ == "__main__":
    main()
