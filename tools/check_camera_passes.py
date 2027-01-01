"""Review eight existing raster passes against a registered camera and point manifest."""

import argparse
import base64
import json
from pathlib import Path

from frametrace.asset_review import run
from frametrace.cg_gate import load_strict
from frametrace.cg_render import checked_volume
from frametrace.fusion import sha
from frametrace.industrial_review.common import fields, ident, items, need


def evaluate(source):
    data = load_strict(source)
    fingerprint = sha(source)
    need(
        type(data) is dict
        and type(data.get("raster")) is dict
        and data == load_strict(source),
        "需要带 raster 的机位原件",
    )
    paths = {}
    for view in items(data["raster"].get("views"), 8, 8):
        need(type(view) is dict, "需每个机位的图层信息")
        name = ident(view.get("name"))
        for kind in ("object_id", "z_mm", "specular"):
            pin = fields(view.get(kind), "sha256")["sha256"]
            path = source.parent / f"{name}-{kind}.png"
            need(
                path not in paths
                and path.is_file()
                and not path.is_symlink()
                and 0 < path.stat().st_size <= 6_000_000,
                "图层重复、缺失或超过 6 MB",
            )
            paths[path] = pin
            view[kind]["png"] = base64.b64encode(path.read_bytes()).decode("ascii")
    result = run(27, data)
    need(
        sha(source) == fingerprint
        and all(sha(file) == expected for file, expected in paths.items()),
        "回读时机位或图层发生变化",
    )
    result["source_sha256"] = fingerprint
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = checked_volume()
    if (
        not root
        or args.output.resolve() != args.output
        or root / "projects" not in args.output.parents
    ):
        parser.error("请使用核验工作盘内的新文件")
    result = evaluate(args.manifest)
    with args.output.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(result["state"], len(result["raster"]["samples"]))
    return 2 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
