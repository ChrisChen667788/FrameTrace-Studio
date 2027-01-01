"""801–850. Offline finite-radius contact and wet-mill restart comparison."""

import argparse
import json
from pathlib import Path

from frametrace.cg_dynamics_next import review
from frametrace.cg_field import require
from frametrace.cg_refine import digest
from frametrace.storage_profile import storage_root
from tools.cg_refine import read, write


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "verify"))
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--start", type=int, default=4)
    parser.add_argument("--count", type=int, default=4)
    args = parser.parse_args(argv)
    root = storage_root()
    out = args.output.absolute()
    require(
        out == out.resolve() and (not root or root / "projects" in out.parents),
        "Use separate study folder",
    )
    if args.action == "run":
        require(not out.exists(), "Never overwrite a reference")
    else:
        previous = read(out)
        require(
            previous["signed_off"] is previous["calibrated"] is False
            and previous["simulation_updates"] == [],
            "Trial scope mismatch",
        )
    result = review(read(args.source), args.start, args.count)
    require(
        digest(read(args.source)) == result["source"],
        "Source changed during experiment",
    )
    if args.action == "run":
        require(
            len(json.dumps(result, separators=(",", ":"), allow_nan=False).encode())
            <= 16 * 1024**2,
            "Use a shorter interval",
        )
        write(out, result)
    require(digest(result) == digest(read(out)), "Trial or readback mismatch")
    print(
        json.dumps(
            {"digest": digest(result), "time": result["time"], "signed_off": False},
            allow_nan=False,
        )
    )


if __name__ == "__main__":
    main()
