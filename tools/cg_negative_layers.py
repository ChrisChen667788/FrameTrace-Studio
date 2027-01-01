"""Extract a full-float compositing window and inspect the pre-quantisation colour transform."""

import argparse
from pathlib import Path

from frametrace.cg_gate import check
from frametrace.cg_negative import hash_pixels, open_linear
from frametrace.cg_negative_layers import (
    bounds,
    diagnose,
    insert,
    read_layers,
    write_layers,
)
from frametrace.cg_render import checked_volume, write
from frametrace.fusion import sha


def package(source, pin, target, rect, config, compression="ZIP", **options):
    check(
        source.is_file() and not source.is_symlink() and sha(source) == pin,
        "原始底片摘要有误",
    )
    base, h = open_linear(source)
    frame = h["ftFrame"]
    canvas = [base.shape[1], base.shape[0]]
    roi = base[bounds(canvas, rect)]
    planes, diagnostics = diagnose(roi, config, **options)
    check(sha(source) == pin, "生成诊断时底片改变")
    target.mkdir(mode=0o700)
    path = target / "window.exr"
    receipt = write_layers(path, canvas, rect, frame, pin, planes, compression)
    decoded, manifest = read_layers(path, receipt["sha256"])
    composite = insert(base, pin, frame, decoded, manifest)
    check(
        hash_pixels(composite) == h["ftPixels"] and sha(source) == pin,
        "回贴与源文件不一致",
    )
    output = {
        **receipt,
        "compression": compression,
        "reassembled_pixel_sha": h["ftPixels"],
        "colour": diagnostics,
    }
    write(target / "window.json", output)
    return output


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for key in ["source", "target", "config"]:
        cli.add_argument(key, type=Path)
    cli.add_argument("--pin", required=True)
    cli.add_argument(
        "--rect",
        type=int,
        nargs=4,
        required=True,
        metavar=("X", "Y", "WIDTH", "HEIGHT"),
    )
    cli.add_argument("--ev", type=float, default=0.0)
    cli.add_argument("--saturation", type=float, default=1.0)
    cli.add_argument("--view", default="AgX")
    cli.add_argument("--display", default="sRGB")
    cli.add_argument("--compression", choices=["ZIP", "PIZ"], default="ZIP")
    args = cli.parse_args()
    root = checked_volume()
    check(
        root in args.source.parents
        and root / "projects" in args.target.parents
        and args.source.resolve() == args.source
        and args.target.resolve() == args.target,
        "请使用外盘同卷原件和新工程目录",
    )
    doc = package(**vars(args))
    print(
        doc["frame"],
        doc["rect"],
        len(doc["planes"]),
        doc["colour"]["diagnostics"],
        doc["reassembled_pixel_sha"],
    )


if __name__ == "__main__":
    main()
