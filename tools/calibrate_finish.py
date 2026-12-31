"""Extract bounded appearance references from a local JSON list of trusted photos."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageCms

from frametrace.photo_finish import PhotoError, calibrate
from tools.direct_scene import save


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise PhotoError("照片清单存在重复字段")
    return data


def run(manifest, output):
    if (
        manifest.is_symlink()
        or not manifest.is_file()
        or manifest.stat().st_size > 131072
    ):
        raise PhotoError("请使用本地照片清单")
    if output.exists() or output.is_symlink():
        raise PhotoError("请选择新的输出文件")
    rows = json.loads(manifest.read_bytes(), object_pairs_hook=_unique)
    result = calibrate(rows, manifest.parent)
    save(output, result)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "manifest",
        type=Path,
        help='私有 JSON 数组，每项含 file、sha256、source（field-photo / field-copy / video-frame / reference-photo）和 regions，例如 {"drum":[0.2,0.3,0.4,0.5]}，按显示方向左上、右下相对坐标。',
    )
    p.add_argument("output", type=Path, help="新的本地外观参数 JSON")
    args = p.parse_args()
    try:
        fitted = run(args.manifest, args.output)
    except (
        OSError,
        TypeError,
        ValueError,
        Image.DecompressionBombError,
        ImageCms.PyCMSError,
        OverflowError,
        RecursionError,
    ) as exc:
        reason = str(exc) if isinstance(exc, PhotoError) else type(exc).__name__
        p.exit(2, f"照片外观标定未完成 · {reason}\n")
    print(f"已提取 {len(fitted['materials'])} 组外观参考。结果不代表实测材质参数。")


if __name__ == "__main__":
    main()
