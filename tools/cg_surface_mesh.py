"""Rebuild an indexed, variable-topology mesh for selected fluid states."""

import argparse
from pathlib import Path

import numpy as np

from frametrace.cg_field import require
from frametrace.cg_fluid_audit import audit
from frametrace.cg_refine import digest
from frametrace.cg_render import RESERVE, checked_volume, guard
from frametrace.cg_surface_mesh import measure, reconstruct
from frametrace.fusion import sha
from tools.cg_refine import read, write


def run(source, out, frames, samples):
    reference = read(source)
    audit(reference)
    require(
        frames
        and frames == sorted(set(frames))
        and all(type(i) is int and 0 <= i < len(reference["frames"]) for i in frames),
        "Invalid zero-based frame list",
    )
    guard(
        out.parent, RESERVE + len(frames) * samples**3 * 256, out.parent.stat().st_dev
    )
    out.mkdir(mode=0o700)
    rows = []
    for index in frames:
        state = reference["frames"][index]
        points = [p[:3] for p in state["fluid"]]
        v, f, row = reconstruct(points, reference["dx"], samples)
        dest = out / f"fluid-{index:03}.npz"
        with dest.open("xb") as fp:
            np.savez(fp, vertices=v, faces=f.astype(np.int32))
        with np.load(dest, allow_pickle=False) as z:
            require(
                np.array_equal(v, z["vertices"])
                and np.array_equal(f, z["faces"])
                and row == row | measure(z["vertices"], z["faces"]),
                "Reopen mismatch",
            )
        rows.append(
            row
            | {"index": index, "t": state["t"], "file": dest.name, "sha256": sha(dest)}
        )
    report = {
        "schema": "ft.phase.mesh.1",
        "source": digest(reference),
        "solver_axes": "xyz-m",
        "records": rows,
        "signed_off": False,
        "calibrated": False,
    }
    write(out / "mesh.json", report)
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--frames", type=int, nargs="+", required=True)
    p.add_argument("--samples", type=int, choices=(12, 24, 48, 64), default=24)
    a = p.parse_args()
    root = checked_volume()
    require(
        a.out.resolve() == a.out and (not root or root / "projects" in a.out.parents),
        "Use an independent project",
    )
    info = run(a.source, a.out, a.frames, a.samples)
    print("verified meshes", len(info["records"]))


if __name__ == "__main__":
    main()
