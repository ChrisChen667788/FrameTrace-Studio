"""Run or fully replay one isolated mill sensitivity trial on CPU."""

import argparse
import json
from pathlib import Path

from frametrace import cg_phase as phase
from frametrace import cg_phase_surface as surface
from frametrace.cg_field import require
from frametrace.storage_profile import storage_root
from tools.cg_refine import read, write

MODES = {
    "baseline": (0.0, 0),
    "wall": (phase.FRICTION, 0),
    "lift": (0.0, 1),
    "combined": (phase.FRICTION, 1),
    "fine": (phase.FRICTION, 2),
}
LAYERS = {
    "layers": (24, surface.DEFAULT_RADIUS),
    "dense": (48, surface.DEFAULT_RADIUS),
    "wide": (48, 1.0),
}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("run", "verify"))
    p.add_argument("mode", choices=(*MODES, *LAYERS, "screen"))
    p.add_argument("source", type=Path)
    p.add_argument("dest", type=Path)
    args = p.parse_args(argv)
    root = storage_root()
    out = args.dest.absolute()
    if out.resolve() != out or (root and root / "projects" not in out.parents):
        p.error("输出只能写在独立项目目录")
    if args.action == "run":
        require(not out.exists(), "禁止覆盖原件")
    source = read(args.source)
    if args.mode == "screen":
        result = surface.screen(source)
        metrics = {
            "candidate_frames": len(result["candidates"]),
            "frames_checked": result["frames_checked"],
        }
    elif args.mode in MODES:
        result = phase.experiment(source, *MODES[args.mode])
        metrics = {
            k: result[k]
            for k in (
                "peak_cfl",
                "max_momentum_error_ns",
                "max_contact_identity_error_j",
            )
        }
        metrics.update(result["frames"][-1])
    else:
        result = surface.report(source, *LAYERS[args.mode])
        metrics = {k: v for k, v in result.items() if k != "frames"}
    if args.action == "run":
        write(out, result)
    require(phase.digest(read(out)) == phase.digest(result), "复算与报告不符")
    print(
        json.dumps(
            {"mode": args.mode, "result": metrics, "signed_off": False}, allow_nan=False
        )
    )


if __name__ == "__main__":
    main()
