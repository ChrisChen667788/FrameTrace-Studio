"""Join a full six-shot Blender reopen inspection to the Metal evidence stream."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from frametrace.fusion import CUTS, LENGTH, NAMES, moment
from frametrace.fusion_qc import check


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("证据包含重复字段")
    return obj


def inspect(geometry: Path, depth: Path):
    source = geometry.read_bytes()
    raw = depth.read_bytes()
    rows = json.loads(source, object_pairs_hook=unique)
    lines = raw.splitlines()
    if type(rows) is not list or len(rows) != LENGTH or len(lines) != LENGTH:
        raise ValueError(f"复开记录和深度记录都必须包含 {LENGTH} 帧")
    merged = []
    for i, (scene, line) in enumerate(zip(rows, lines, strict=True), 1):
        render = json.loads(line, object_pairs_hook=unique)
        shot, _, tick = moment(i)
        for row, fields in (
            (scene, {"frame", "view", "error_m", "min_gap_m"}),
            (render, {"frame", "depth_m", "visible", "projected", "total"}),
        ):
            if type(row) is not dict or set(row) != fields:
                raise ValueError(f"第 {i} 帧证据字段不匹配")
            if type(row["frame"]) is not int or row["frame"] != i:
                raise ValueError(f"第 {i} 帧顺序不匹配")
        if scene["view"] != NAMES[shot] or render["total"] != (
            13 if tick is None else 54
        ):
            raise ValueError(f"第 {i} 帧镜头或跟踪主体数不匹配")
        hits = render["depth_m"]
        if type(hits) is not list or len(hits) > 64 * 36:
            raise ValueError(f"第 {i} 帧深度网格无效")
        merged.append(
            scene
            | render
            | {"subject_set": "assembly_anchors" if tick is None else "particles"}
        )
    report = check(merged, CUTS)
    report["evidence"] = {
        "geometry_sha256": hashlib.sha256(source).hexdigest(),
        "depth_sha256": hashlib.sha256(raw).hexdigest(),
        "depth": "64x36 opaque first-hit ranges in scene metres, misses omitted",
        "assembly_anchors": "opaque subassembly ID at 7 drum and 6 drive anchor projections",
        "particles": "54 centres, particle layer ID plus front distance tolerance",
        "min_gap_m": "simulation metres, absent in exterior shots",
        "error_m": "maximum position or scale deviation in scene metres",
    }
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("geometry", type=Path)
    parser.add_argument("depth", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        report = inspect(args.geometry, args.depth)
        payload = json.dumps(report, ensure_ascii=False, allow_nan=False)
        with args.output.open("x", encoding="utf8") as output:
            output.write(payload + "\n")
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    print(report["status"], json.dumps(report["summary"], allow_nan=False))
    sys.exit(0 if report["passed"] else 1)
