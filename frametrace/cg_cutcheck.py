"""Inspect a within-shot change on the original 10-bit luma grid, before resizing."""

import subprocess

from .fusion import sha


def tile_delta(before, after):
    import numpy as np

    if (
        before.shape != after.shape
        or before.ndim != 2
        or before.dtype != np.dtype("<u2")
        or after.dtype != before.dtype
    ):
        raise ValueError("需要相同尺寸的十位亮度平面")
    h, w = before.shape
    if h % 9 or w % 16 or h == 0 or w == 0 or max(before.max(), after.max()) > 1023:
        raise ValueError("检查尺寸或码值范围")
    difference = after.astype("i2") - before.astype("i2")
    tiles = difference.reshape(9, h // 9, 16, w // 16)
    avg = tiles.mean(axis=(1, 3))
    large = (np.abs(tiles) >= 128).mean(axis=(1, 3))
    regions = []
    for y, x in zip(*np.where((abs(avg) > 80) & (large >= 0.35)), strict=True):
        regions.append(
            {
                "x": int(x * w // 16),
                "y": int(y * h // 9),
                "mean_change": round(float(avg[y, x]), 3),
            }
        )
    return {
        "tile_wh": [w // 16, h // 9],
        "code_range": "10 bit Y",
        "full_mean_abs": round(float(np.abs(difference).mean()), 3),
        "pct_at_least_128": round(100 * float(np.mean(np.abs(difference) >= 128)), 4),
        "tiles": regions,
        "min_avg": round(float(avg.min()), 3),
        "max_avg": round(float(avg.max()), 3),
        "review": bool(regions),
    }


def native_tail(clip, fingerprint, count, opening=False):
    import numpy as np

    if not 2 <= count <= 24 or clip.is_symlink() or sha(clip) != fingerprint:
        raise ValueError("切点源文件或帧数有误")
    result = subprocess.run(
        [
            "nice",
            "-n",
            "14",
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-i",
            str(clip),
            "-an",
            "-vf",
            "trim=end_frame=2,extractplanes=y"
            if opening
            else f"trim=start_frame={count - 2},extractplanes=y",
            "-pix_fmt",
            "gray10le",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        stdout=subprocess.PIPE,
        check=True,
    )
    frames = np.frombuffer(result.stdout, dtype="<u2")
    if len(frames) != 3840 * 2160 * 2 or sha(clip) != fingerprint:
        raise ValueError("原始亮度解码不符")
    return tile_delta(*frames.reshape(2, 2160, 3840))
