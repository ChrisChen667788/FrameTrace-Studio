"""Optional checkout-local macOS external storage. Never create mount points."""

import argparse
import json
import os
import plistlib
import subprocess
import tempfile
from pathlib import Path
from uuid import UUID, uuid4

BASE = Path(__file__).resolve().parents[1]
PROFILE = BASE / "workspace.local" / "storage.json"
PROFILE_ERRORS = (
    OSError,
    ValueError,
    subprocess.SubprocessError,
    plistlib.InvalidFileException,
)


def _configuration():
    if PROFILE.parent.is_symlink() or PROFILE.is_symlink():
        raise ValueError("不能使用链接作为镜证存储配置")
    try:
        settings = json.loads(PROFILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    if not isinstance(settings, dict) or not all(
        isinstance(settings.get(k), str) for k in ("mount", "uuid", "root")
    ):
        raise ValueError("镜证存储配置缺少 mount、uuid 或 root")
    return settings


def _mounted_info(mount):
    return plistlib.loads(
        subprocess.check_output(
            ["/usr/sbin/diskutil", "info", "-plist", str(mount)], timeout=5
        )
    )


def _verify(settings):
    mount = Path(settings["mount"])
    root = Path(settings["root"])
    if (
        not mount.is_absolute()
        or not mount.is_mount()
        or mount.resolve(strict=True) != mount
        or mount not in root.parents
    ):
        raise ValueError("外盘未挂载或目录不在指定卷内")
    info = _mounted_info(mount)
    if (
        not info.get("VolumeUUID")
        or UUID(info["VolumeUUID"]) != UUID(settings["uuid"])
        or info.get("MountPoint") != str(mount)
        or info.get("Internal") is not False
        or info.get("Writable") is not True
    ):
        raise ValueError("外盘卷身份不符或不可写")
    device = mount.stat().st_dev
    for name in (
        "",
        "projects",
        "render",
        "tmp",
        "tests",
        "workspace",
        "workspace/workspace.sqlite",
    ):
        entry = root / name
        if (
            entry.resolve(strict=True) != entry
            or entry.stat().st_dev != device
            or not (entry.is_file() if name.endswith(".sqlite") else entry.is_dir())
            or not os.access(entry, os.W_OK)
        ):
            raise ValueError("外盘工作区不完整、不可写或含重定向")
    return root


def storage_root():
    settings = _configuration()
    return _verify(settings) if settings else None


def open_workspace(path):
    """A managed workspace must already exist, even if the drive disappears at startup."""
    settings = _configuration()
    if settings and Path(path) == Path(settings["root"]) / "workspace":
        return _verify(settings) / "workspace"
    root = Path(path).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def use_temp(root):
    tmp = root / "tmp"
    supplied = os.environ.get("TMPDIR")
    if supplied:
        current = Path(supplied).resolve()
        if (
            current.is_relative_to(root)
            and current.is_dir()
            and current.stat().st_dev == root.stat().st_dev
        ):
            tmp = current
    for key in ("TMPDIR", "TMP", "TEMP"):
        os.environ[key] = str(tmp)
    tempfile.tempdir = str(tmp)


def default_home(fallback):
    # Preserve explicit FT_HOME for isolated builds and restore rehearsals.
    settings = _configuration()
    if not settings or fallback is None:
        return fallback
    if Path(fallback) not in (BASE / "workspace", Path(settings["root"]) / "workspace"):
        return fallback
    root = _verify(settings)
    use_temp(root)
    return root / "workspace"


def output_path(parser, path, category, prefix, suffix=""):
    """A caller-supplied output is authoritative. Never guess a path off-volume."""
    if path is not None:
        return path
    try:
        root = storage_root()
    except PROFILE_ERRORS as exc:
        parser.error(f"外盘预检失败，已停止写入。{exc}")
    if not root:
        parser.error("请指定输出位置或配置外盘工作区")
    use_temp(root)
    return root / category / f"{prefix}-{uuid4().hex}{suffix}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["root", "run"])
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        root = storage_root()
    except PROFILE_ERRORS as exc:
        parser.error(f"外盘预检失败，已停止写入。{exc}")
    if not root:
        parser.error("请先配置 workspace.local/storage.json")
    if args.mode == "root":
        print(root)
        return
    if not args.command:
        parser.error("run 后需要命令")
    use_temp(root)
    os.environ.update(
        FT_HOME=str(root / "workspace"),
        FT_PROJECTS=str(root / "projects"),
        FT_RENDER_DIR=str(root / "render"),
        PYTEST_DEBUG_TEMPROOT=str(root / "tests"),
        PYTHONDONTWRITEBYTECODE="1",
        RUFF_CACHE_DIR=str(root / "tmp" / "ruff"),
    )
    os.environ.pop("FT_POINTER", None)
    os.execvp(args.command[0], args.command)


if __name__ == "__main__":
    main()
