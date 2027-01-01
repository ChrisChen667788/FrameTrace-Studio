"""Render local teaching and CAD sections or time the 20-fixture check."""

import argparse
import json
import math
import time
from pathlib import Path

from frametrace.cg_gate import load_strict
from frametrace.cg_render import checked_volume
from frametrace.industrial_review.oblique import SectionProbe, compare_planes, drawing


def save(folder, reports):
    folder.mkdir()
    for i, r in enumerate(reports):
        (folder / f"{i}.svg").write_text(drawing(r))
        (folder / f"{i}.json").write_text(
            json.dumps(r, allow_nan=False, ensure_ascii=False)
        )


def fixture(i):
    holes = [
        {"x": j * 10 - 15, "y": 3 * (j % 2), "radius_mm": 2 + 0.1 * j}
        for j in range(i % 5)
    ]
    return {
        "part": f"disc{i}",
        "radius_mm": 24 + 0.5 * i,
        "depth_mm": 40,
        "holes": holes,
        "z_mm": 19,
        "tolerance_mm": 0.05,
        "wall_guard_mm": 1,
        "teaching_mesh": None,
    }


def benchmark(dest):
    dest.mkdir()
    timings = []
    rows = []
    for i in range(20):
        design = fixture(i)
        t = time.perf_counter()
        probe = SectionProbe(design)
        prepare = time.perf_counter() - t
        reports = []
        for n in ([0.1, 0.2, 1], [-0.2, 0.05, 1], [0.06, -0.24, 1]):
            t = time.perf_counter()
            report = probe.section(n)
            timings.append((time.perf_counter() - t) * 1000)
            expected = (
                math.pi
                * (
                    design["radius_mm"] ** 2
                    - sum(h["radius_mm"] ** 2 for h in design["holes"])
                )
                * math.hypot(*n)
            )
            rows.append(
                {
                    "part": design["part"],
                    "normal": n,
                    "prepare_s": prepare,
                    "elapsed_ms": timings[-1],
                    "expected_rings": len(design["holes"]) + 1,
                    "mesh_rings": len(report["mesh_loops"]),
                    "cad_rings": len(report["cad_rings"]),
                    "missing": report["missing"],
                    "unmatched": report["unmatched"],
                    "state": report["state"],
                    "analytic_area_error_mm2": abs(
                        expected - report["material_area_mm2"]
                    ),
                }
            )
            reports.append(report)
        save(dest / str(i), reports)
    p95 = sorted(timings)[math.ceil(len(timings) * 0.95) - 1]
    ok = all(
        row["state"] == "review"
        and row["analytic_area_error_mm2"] < 1e-6
        and row["cad_rings"] == row["mesh_rings"] == row["expected_rings"]
        for row in rows
    )
    summary = {
        "sections": len(rows),
        "ring_total": sum(r["expected_rings"] for r in rows),
        "all_match": ok,
        "p95_ms": p95,
        "max_ms": max(timings),
        "signed_off": False,
    }
    (dest / "benchmark.json").write_text(json.dumps(summary | {"rows": rows}, indent=2))
    print(summary)
    return ok and p95 <= 150


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    mode = cli.add_mutually_exclusive_group(required=True)
    mode.add_argument("--benchmark", action="store_true")
    mode.add_argument("--input", type=Path)
    args = cli.parse_args()
    dest = args.destination
    if dest.resolve() != dest or checked_volume() / "projects" not in dest.parents:
        cli.error("请使用已验证的外盘项目目录")
    if args.benchmark:
        return 0 if benchmark(dest) else 2
    reports = compare_planes(load_strict(args.input))
    save(dest, reports)
    return 0 if all(r["ok"] for r in reports) else 2


if __name__ == "__main__":
    raise SystemExit(main())
