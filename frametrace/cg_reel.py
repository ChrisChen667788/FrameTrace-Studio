"""Secondary, explicitly pinned EXR destination. Never switch the primary workspace."""

import hashlib
import os
import plistlib
import shutil
import subprocess
from pathlib import Path
from uuid import UUID

from .cg_negative import budget
from .cg_render import checked_volume, read


def volume(mount):
    if (
        mount.parent != Path("/Volumes")
        or not mount.is_mount()
        or mount.resolve(strict=True) != mount
    ):
        raise ValueError("请选择已挂载的独立外置卷")
    info = plistlib.loads(
        subprocess.check_output(
            ["/usr/sbin/diskutil", "info", "-plist", str(mount)], timeout=25
        )
    )
    if (
        info["MountPoint"] != str(mount)
        or info.get("Writable") is not True
        or info.get("Internal") is not False
    ):
        raise ValueError("外置盘不可写或身份有误")
    return {
        "key": hashlib.sha256(UUID(info["VolumeUUID"]).bytes).hexdigest(),
        "format": info["FilesystemType"],
        "block": info["VolumeAllocationBlockSize"],
    }


def bind(folder):
    home = checked_volume()
    if (
        not home
        or folder.resolve(strict=True) != folder
        or not folder.is_dir()
        or folder.parent.name != "FrameTrace-EXR"
    ):
        raise ValueError("请使用独立盘 FrameTrace-EXR 下的项目目录")
    mount = folder.parent.parent
    rec = volume(mount)
    if (
        folder.stat().st_dev != mount.stat().st_dev
        or folder.stat().st_dev == home.stat().st_dev
    ):
        raise ValueError("不能与工作盘混用")
    return rec | {"path": str(folder), "device": folder.stat().st_dev}


def capacity(folder):
    free = shutil.disk_usage(folder).free
    one = budget(3840, 2160, 1440, free)
    from .cg_render import RESERVE

    both = 2 * one["required_free_bytes"] - RESERVE
    return one | {"two_copies_bytes": both, "two_copies_fit": free >= both}


def bound(profile):
    contents = read(profile)
    root = Path(contents["path"])
    live = bind(root)
    if any(live[k] != contents[k] for k in ("key", "path", "format", "block")):
        raise ValueError("请核对外置卷及文件系统")
    return root, live["device"]


def space(folder, device, needed):
    if (
        folder.resolve(strict=True) != folder
        or folder.stat().st_dev != device
        or shutil.disk_usage(folder).free < needed
    ):
        raise OSError("空间不足或工作盘已改变")


def exclusive_file(path, contents):
    with path.open("xb") as stream:
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
