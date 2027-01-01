"""Explicit CPU-only A/B run for the stationary wall support operator."""

import argparse
import json
from pathlib import Path

from frametrace.cg_field import require
from frametrace.cg_refine import digest
from frametrace.cg_refine_support import compare, experiment, split_ledger
from frametrace.storage_profile import storage_root
from tools.cg_refine import CASES, files, read, write


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action", choices=("report", "verify", "time", "space", "split", "split-verify")
    )
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    args = p.parse_args(argv)
    root = storage_root()
    if root and root / "projects" not in args.dest.resolve().parents:
        p.error("使用外盘独立工程目录")
    if args.action in ("time", "space"):
        levels, axis = (
            (CASES[:3], "fluid_hz") if args.action == "time" else (CASES[2:], "across")
        )
        sources = [read(files(args.source, n, hz)) for n, hz in levels]
        require(
            [(row["case"]["across"], row["case"]["fluid_hz"]) for row in sources]
            == list(levels),
            "源文件名与实际分辨率不一致",
        )
        runs = [read(args.dest / f"support-{n}-{hz}.json") for n, hz in levels]
        contrast = compare(sources, runs, axis)
        print(json.dumps(contrast, ensure_ascii=False, allow_nan=False, sort_keys=True))
        return
    if args.action in ("report", "split"):
        require(not args.dest.exists(), "已有结果，请换文件名")
    split = args.action in ("split", "split-verify")
    result = (split_ledger if split else experiment)(read(args.source))
    if args.action in ("report", "split"):
        write(args.dest, result)
    require(digest(read(args.dest)) == digest(result), "壁面支撑力实验复算不一致")
    if split:
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return
    print(
        json.dumps(
            {
                "residual_before_j": result["reference_energy"]["unattributed_j"],
                "residual_after_j": result["trial"]["energy"]["unattributed_j"],
                "peak_momentum_error_ns": result["trial"]["impulse_error_ns"],
                "xyz_rms_mm": result["delta"]["xyz_rms_mm"],
                "surface_rms_mm": result["delta"]["surface_rms_mm"],
                "different_pairs": result["delta"]["different_pairs"],
                "signed_off": False,
            },
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
