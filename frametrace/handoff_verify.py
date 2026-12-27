"""Offline, read-only course verification. Python 3.10+; no extraction or execution."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

MEMBERS = ("movie.mp4", "captions.vtt", "index.html")
MANIFEST = "course.json"


def verify(directory, fingerprint):
    folder = Path(directory)
    if folder.is_symlink() or not folder.is_dir():
        return ["请选择解压后的真实目录"]
    root = folder / MANIFEST
    if root.is_symlink() or not root.is_file() or root.stat().st_size > 65536:
        return ["课程清单缺失或非常规文件"]
    data = root.read_bytes()
    if hashlib.sha256(data).hexdigest() != fingerprint.lower():
        return ["清单摘要与独立记录不一致"]
    manifest = json.loads(data)
    if not isinstance(manifest, dict) or set(manifest) != set(MEMBERS):
        return ["清单条目不符"]
    problems = []
    for name in MEMBERS:
        file = folder / name
        if file.is_symlink() or not file.is_file():
            problems.append("缺失或链接 · " + name)
            continue
        value = hashlib.sha256()
        with file.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                value.update(chunk)
        if value.hexdigest() != manifest[name]:
            problems.append("已改变 · " + name)
    for file in folder.iterdir():
        if file.name not in (*MEMBERS, MANIFEST):
            problems.append("额外文件 · " + repr(file.name))
    return problems


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="检查离线课程完整性。须独立取得清单 SHA-256。请将本工具放在课程目录以外。"
    )
    parser.add_argument("folder")
    parser.add_argument("sha256")
    options = parser.parse_args()
    try:
        warnings = verify(options.folder, options.sha256)
    except (OSError, ValueError, RecursionError):
        warnings = ["读取失败，请检查目录权限或重新获取清单"]
    print("\n".join(warnings or ["清单与文件一致，内容及授权仍需单独复核"]))
    sys.exit(1 if warnings else 0)
