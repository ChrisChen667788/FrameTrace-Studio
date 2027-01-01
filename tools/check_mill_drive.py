"""Read existing Mill.Drum / Mill.Drive matrices; no Blender, rendering or asset changes."""

import argparse
import json
import math
from pathlib import Path

from frametrace.cg_gate import unique
from frametrace.cg_render import checked_volume
from frametrace.fusion import CUTS, LENGTH, NAMES, angle, moment, sha
from frametrace.industrial_review.common import integer, items, need, outcome, vector
from frametrace.industrial_review.spatial_drive import _pair

# Teaching model dimensions from tools/assembly_mill.py, in millimetres.
CENTRES = {"drum": [0, 0, 3350], "drive": [3340, 3370.421, 2570]}


def _angle_x(matrix, centre):
    m = vector(matrix, 16)
    theta = math.atan2(m[9], m[5])
    c, s = math.cos(theta), math.sin(theta)
    expected = [1, 0, 0, None, 0, c, -s, None, 0, s, c, None, 0, 0, 0, 1]
    need(
        all(abs(value - e) <= 1e-6 for value, e in zip(m, expected) if e is not None),
        "不是刚性绕 X 轴运动",
    )
    pivot = [math.sumprod(m[i : i + 3], centre) + 1000 * m[i + 3] for i in (0, 4, 8)]
    return theta, math.dist(pivot, centre)


def review(rows):
    items(rows, LENGTH, LENGTH)
    axis = [1, 0, 0]
    k, _, _, pair = _pair(
        {"type": "external", "driving": 164, "driven": 23},
        axis,
        axis,
        *CENTRES.values(),
        {"module_mm": 37, "backlash_mm": 0, "flank": 0},
    )
    failures = []
    shots = []
    for f, row in enumerate(rows, 1):
        need(
            type(row) is dict and "frame" in row and integer(row["frame"], f, f) == f,
            "帧号缺失或倒序",
        )
        shot, _, tick = moment(f)
        need(
            row.get("view") == NAMES[shot] and "tick" in row and row["tick"] == tick,
            "镜头与回放时钟不匹配",
        )
        if f in CUTS:
            shots.append(
                {
                    "id": shot + 1,
                    "name": NAMES[shot],
                    "count": 0,
                    "max_pivot_mm": 0,
                    "max_phase_deg": 0,
                    "max_pair_deg": 0,
                }
            )
        record = shots[shot]
        record["count"] += 1
        measured = {}
        for part, gear in (("drum", 1), ("drive", k)):
            need(part in row, "缺少装配矩阵")
            observed, error = _angle_x(row[part], CENTRES[part])
            expected = angle(f) * gear
            delta = math.remainder(observed - expected, math.tau)
            measured[part] = expected + delta
            record["max_pivot_mm"] = max(error, record["max_pivot_mm"])
            record["max_phase_deg"] = max(
                abs(math.degrees(delta)), record["max_phase_deg"]
            )
            if error > 0.01 or abs(math.degrees(delta)) > 0.1:
                failures.append(
                    {
                        "frame": f,
                        "part": part,
                        "phase_deg": math.degrees(delta),
                        "pivot_mm": error,
                    }
                )
        residual = abs(math.degrees(measured["drive"] - k * measured["drum"]))
        record["max_pair_deg"] = max(residual, record["max_pair_deg"])
        if residual > 0.1:
            failures.append({"frame": f, "pair_deg": residual})
    return outcome(
        ["装配运动或轴心残差超限"] if failures else [],
        operation=22,
        frames=len(rows),
        pair=pair,
        shots=shots,
        failures=failures,
        orders=0,
        signed_off=False,
        scope="原有教学装配的逐帧矩阵与既定镜头时钟。37 mm 为中心距推算的标称模数，零齿隙为理想对照。矩阵无法排除帧间多转，未标定现场齿隙或载荷。",
    )


def audit(source):
    need(
        source.is_file()
        and not source.is_symlink()
        and source.stat().st_size <= 64 * 1024**2,
        "缺少常规帧缓存或超出容量",
    )
    fingerprint = sha(source)
    data = json.loads(source.read_bytes(), object_pairs_hook=unique)
    result = review(data)
    need(sha(source) == fingerprint, "核验中途源文件变化")
    result["source_sha256"] = fingerprint
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    root = checked_volume()
    if (
        not root
        or args.destination.resolve() != args.destination
        or root / "projects" not in args.destination.parents
    ):
        cli.error("请选择已核验外盘 projects 下的新 JSON 文件")
    result = audit(args.source)
    with args.destination.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(result["state"], result["frames"], len(result["failures"]))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
