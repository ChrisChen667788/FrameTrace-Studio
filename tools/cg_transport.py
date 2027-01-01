"""Diagnostic EXR sequence. Independent of all render masters and excluded from production ingestion."""

import argparse
import hashlib
import io
import json
import struct
import time
from pathlib import Path

from frametrace.cg_reel import bind, bound, capacity, exclusive_file, space
from frametrace.cg_render import RESERVE, checked_volume, digest, write
from frametrace.fusion import LENGTH, sha

TAG = "frametrace.transport-only.1"
MARKER = 0x13572468


def encode(values):
    import OpenEXR as exr

    stream = io.BytesIO()
    with exr.File(
        {"compression": exr.ZIP_COMPRESSION, "ftTestFrame": MARKER, "ftTestOnly": TAG},
        {"RGBA": values},
        num_threads=1,
    ) as image:
        image.write(stream)
    return stream.getvalue()


def parts(blob, height):
    # Only parse the simple ZIP layout just emitted by encode(). Do not accept external files.
    if height % 16 or blob[:8] != b"\x76\x2f\x31\x01\x02\x00\x00\x00":
        raise ValueError("模板类型错误")
    i = 8
    while blob[i]:
        pos = blob.index(0, blob.index(0, i) + 1) + 1
        i = pos + 4 + struct.unpack_from("<I", blob, pos)[0]
    table = i + 1
    offsets = struct.unpack_from(f"<{height // 16}Q", blob, table)
    last = offsets[-1]
    y, size = struct.unpack_from("<II", blob, last)
    if (
        min(offsets) != table + len(offsets) * 8
        or y != height - 16
        or last + 8 + size != len(blob)
    ):
        raise ValueError("模板块次序无效")
    tag = blob.index(b"ftTestFrame\x00int\x00") + len(b"ftTestFrame\x00int\x00") + 4
    if struct.unpack_from("<I", blob, tag)[0] != MARKER:
        raise ValueError("帧标识无效")
    return tag, last


class Chart:
    """Preserve 134 fixed ZIP blocks. The last 16 scanlines are newly encoded by OpenEXR per frame."""

    def __init__(self, width=3840, height=2160):
        import numpy as np

        if height % 16 or height < 32 or width < 32:
            raise ValueError("检查图尺寸错误")
        self.width = width
        self.height = height
        image = np.empty((height, width, 4), dtype="<f4")
        palette = [
            (-0.125, 0.18, 2.0, 1.0),
            (0.01, 0.03, 0.01, 0.25),
            (0.18, 0.18, 0.18, 1.0),
            (1.0, 1.0, 1.0, 1.0),
            (8.0, 3.0, 0.6, 1.0),
            (0.0, 0.0, 0.0, 0.0),
        ]
        for i, color in enumerate(palette):
            image[:, width * i // 6 : width * (i + 1) // 6] = color
        blob = encode(image)
        self.tag, last = parts(blob, height)
        self.base = bytearray(blob[: last + 4])
        self.fixed = hashlib.sha256(memoryview(image[:-16]).cast("B"))

    def frame(self, n):
        import numpy as np

        if type(n) is not int or not 1 <= n <= LENGTH:
            raise ValueError("帧号越界")
        tail = np.zeros((16, self.width, 4), dtype="<f4")
        tail[..., 3] = 1
        for j in range(11):
            tail[:10, self.width * j // 11 : self.width * (j + 1) // 11, :3] = (
                1 if (n >> j) & 1 else 0
            )
        tail[10:, :, :3] = n / 2048
        expected = self.fixed.copy()
        expected.update(memoryview(tail).cast("B"))
        last = encode(tail)
        _, offset = parts(last, 16)
        struct.pack_into("<I", self.base, self.tag, n)
        return bytes(self.base) + last[offset + 4 :], expected.hexdigest()


def verify_one(path, n, expected, w=3840, h=2160):
    import numpy as np
    import OpenEXR as exr

    if path.is_symlink() or path.stat().st_size > 16 * 1024**2:
        raise ValueError("不是测试图")
    with exr.File(str(path), header_only=True, num_threads=1) as f:
        hdr = f.header()
        if (
            len(f.parts) != 1
            or hdr.get("ftTestOnly") != TAG
            or hdr.get("ftTestFrame") != n
            or hdr["type"] != exr.scanlineimage
            or hdr["compression"] != exr.ZIP_COMPRESSION
            or not np.array_equal(hdr["displayWindow"], hdr["dataWindow"])
            or list(hdr["dataWindow"][0]) != [0, 0]
            or list(hdr["dataWindow"][1]) != [w - 1, h - 1]
            or {c.name for c in hdr["channels"]} != set("RGBA")
        ):
            raise ValueError("测试图错序或画幅异常")
    with exr.File(str(path), num_threads=1) as f:
        x = f.channels()["RGBA"].pixels
        if (
            x.shape != (h, w, 4)
            or x.dtype != np.float32
            or hashlib.sha256(memoryview(x).cast("B")).hexdigest() != expected
        ):
            raise ValueError("测试图浮点值不一致")


def exercise(profile, folder, report, n=1440):
    root, device = bound(profile)
    if folder.parent != root or folder.is_symlink() or folder.resolve() != folder:
        raise ValueError("检查输出目录")
    if type(n) is not int or not 1 <= n <= LENGTH:
        raise ValueError("数量错误")
    space(root, device, RESERVE + 2**30)
    folder.mkdir(exist_ok=True)
    # Reject stale success if a resumed verification stops before checkpoint 1.
    write(
        report,
        {
            "schema": TAG,
            "signed_off": False,
            "rendered_master": False,
            "length": n,
            "read": 0,
            "complete": False,
        },
    )
    chart = Chart()
    start = time.monotonic()
    rows = []
    for f in range(1, n + 1):
        space(folder, device, RESERVE + 32 * 1024**2)
        if (report.parent / "PAUSE").exists():
            raise ValueError("测试暂停")
        file = folder / f"{f:04}.exr"
        data, pixel = chart.frame(f)
        if not file.exists():
            exclusive_file(file, data)
        if file.is_symlink() or not file.is_file():
            raise ValueError("拒绝外链或非普通文件")
        actual = sha(file)
        if actual != hashlib.sha256(data).hexdigest():
            raise ValueError("原有校验帧不匹配，保留待查")
        rows.append({"n": f, "pixel": pixel, "sha256": actual, "size": len(data)})
        if f % 60 == 0 or f == n:
            print("written", f, round(time.monotonic() - start, 2), flush=True)
    info = {
        "schema": TAG,
        "signed_off": False,
        "rendered_master": False,
        "length": n,
        "format": "3840x2160 RGBA FLOAT ZIP",
        "frames": rows,
        "series": digest(rows),
        "bytes": sum(r["size"] for r in rows),
    }
    write(report.parent / "written.json", info)
    for f, row in enumerate(rows, 1):
        path = folder / f"{f:04}.exr"
        space(folder, device, RESERVE)
        if (report.parent / "PAUSE").exists():
            raise ValueError("测试暂停")
        if path.is_symlink() or not path.is_file() or sha(path) != row["sha256"]:
            raise ValueError("读取前文件已变")
        verify_one(path, f, row["pixel"])
        if f == n and bound(profile) != (root, device):
            raise ValueError("重读后介质变化，停止签发完成记录")
        if f % 30 == 0 or f == n:
            write(
                report,
                info
                | {
                    "read": f,
                    "total_s": round(time.monotonic() - start, 3),
                    "complete": f == n,
                },
            )
            print("decoded", f, round(time.monotonic() - start, 2), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["bind", "test"])
    p.add_argument("profile", type=Path)
    p.add_argument("folder", type=Path)
    p.add_argument("--count", type=int, default=1440)
    a = p.parse_args()
    home = checked_volume()
    if (
        not home
        or home / "projects" not in a.profile.resolve().parents
        or a.profile.resolve() != a.profile
        or a.profile.name.casefold() in {"decoded.json", "written.json", "pause"}
    ):
        raise ValueError("配置须在当前项目内，不能与回执或暂停标记同名")
    if a.action == "bind":
        details = bind(a.folder)
        exclusive_file(a.profile, json.dumps(details).encode())
        print(capacity(a.folder))
    else:
        exercise(a.profile, a.folder, a.profile.parent / "decoded.json", a.count)


if __name__ == "__main__":
    main()
