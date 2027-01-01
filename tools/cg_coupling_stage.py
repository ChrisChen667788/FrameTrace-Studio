"""Offline coupling experiment and independent numerical rerun."""

import argparse
import json
from pathlib import Path

from frametrace.cg_coupling_stage import SCHEMA, review
from frametrace.cg_field import require
from frametrace.cg_refine import digest
from frametrace.storage_profile import storage_root
from tools.cg_refine import read, write


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "verify"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", default=4, type=int)
    parser.add_argument("--count", default=4, type=int)
    parser.add_argument("--meter", type=Path)
    args = parser.parse_args(argv)
    root = storage_root()
    out = args.output.absolute()
    require(
        out == out.resolve() and (not root or root / "projects" in out.parents),
        "Use separate study folder",
    )
    if args.action == "run":
        require(not out.exists(), "Never overwrite an artifact")
    else:
        prev = read(out)
        require(
            prev["schema"] == SCHEMA
            and prev["calibrated"] is prev["signed_off"] is False
            and prev["simulation_updates"] == [],
            "Scope mismatch",
        )
    meter = None
    if args.meter:
        require(
            args.meter.is_file()
            and not args.meter.is_symlink()
            and args.meter.stat().st_size <= 4 * 1024**2,
            "Invalid meter file",
        )
        meter = args.meter.read_bytes()
    result = review(read(args.source), args.start, args.count, meter)
    require(
        digest(read(args.source)) == result["source"]
        and (meter is None or args.meter.read_bytes() == meter),
        "Source changed",
    )
    if args.action == "run":
        require(
            len(json.dumps(result, separators=(",", ":"), allow_nan=False).encode())
            <= 16 * 1024**2,
            "Use a shorter window",
        )
        write(out, result)
    require(digest(result) == digest(read(out)), "Independent rerun mismatch")
    print(
        json.dumps(
            {
                "digest": digest(result),
                "summary": result["summary"],
                "signed_off": False,
            },
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
