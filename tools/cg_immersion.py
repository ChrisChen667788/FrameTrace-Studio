"""Audit existing 14/28 point sphere rules independently of any film or production solver."""

import argparse
import math
from pathlib import Path

from frametrace.cg_immersion import compare, integrate
from frametrace.cg_render import checked_volume, write


def benchmark():
    directions = (
        (0, 1, 0),
        (0, -1, 0),
        (1, 0, 0),
        (0, 0, 1),
        (1, 1, 0),
        (1, 1, 1),
        (1, -2, 3),
        (3, 5, -7),
    )
    r = 0.05
    cases = [compare(r, r * i / 100, n) for n in directions for i in range(-100, 101)]
    metrics = {}
    for k in ("14", "28", "surface"):
        errs = [
            row[k]["error"] if k != "surface" else row["surface_error"] for row in cases
        ]
        metrics[k] = {
            "mae": math.fsum(errs) / len(errs),
            "peak": max(errs),
            "rms": math.sqrt(math.fsum(e * e for e in errs) / len(errs)),
        }
    return {
        "schema": "ft.immersion.plane.v1",
        "radius_m": r,
        "normal_count": len(directions),
        "case_count": len(cases),
        "metrics": metrics,
        "worse_28": sum(
            row["28"]["error"] > row["14"]["error"] + 1e-12 for row in cases
        ),
        "cases": cases,
        "tilted_sample": integrate(r, 0.015, (1, -2, 3)),
        "signed_off": False,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("destination", type=Path)
    path = cli.parse_args().destination
    if (
        checked_volume() / "projects" not in path.parents
        or path.resolve() != path
        or path.exists()
    ):
        cli.error("请指定外盘工程下的新文件")
    doc = benchmark()
    write(path, doc)
    print(doc["case_count"], doc["metrics"], doc["worse_28"])


if __name__ == "__main__":
    main()
