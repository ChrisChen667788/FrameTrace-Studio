"""Render the existing X209 panel with no markers and compare it with STEP measurements."""

import argparse
import json
import subprocess
from pathlib import Path

from frametrace import cad
from frametrace.cg_gate import check, load_strict
from frametrace.cg_render import checked_volume
from frametrace.fusion import sha
from frametrace.geometry_next.datum_review import AXES
from frametrace.geometry_next.visible_panel import read_frame
from frametrace.studio_ops import n035


def inspect(source, frames):
    geometry = load_strict(source / "geometry-readback.json")
    recipe = load_strict(source / "recipe.json")
    step = source / "part.step"
    glb = source / "part.glb"
    check(
        not step.is_symlink()
        and not glb.is_symlink()
        and sha(step) == geometry["step_sha256"]
        and sha(glb) == geometry["mesh_sha256"]
        and recipe["family"] == "panel",
        "需要绑定的 X209 面板",
    )
    with cad._LOCK:
        measured, box = n035.measured(step)
        rows, _, ok = n035.inspect(recipe, measured, box, 1e-4)
    check(ok and len(rows) == 5, "面板实体与配方不符")
    names = {
        **{key: key for key in AXES},
        **dict.fromkeys(
            ["translated", "symmetric", "hole_shift", "covered", "partial"], "top"
        ),
    }
    reports = {
        k: read_frame(frames / (k + ".png"), v, box, rows, 5) for k, v in names.items()
    }
    check(
        sha(step) == geometry["step_sha256"] and sha(glb) == geometry["mesh_sha256"],
        "检验时源几何改变",
    )
    return {
        "step_sha256": geometry["step_sha256"],
        "glb_sha256": geometry["mesh_sha256"],
        "frames": reports,
        "signed_off": False,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    cli.add_argument("--blender", default="blender")
    args = cli.parse_args()
    root = checked_volume() / "projects"
    source = args.source
    target = args.destination
    for folder in (target, source):
        check(
            root in folder.parents and folder.resolve() == folder, "仅接受外盘工程目录"
        )
    check(not target.exists() and source not in target.parents, "请提供独立新目录")
    source_file = source / "part.glb"
    check(
        not source_file.is_symlink()
        and sha(source_file)
        == load_strict(source / "geometry-readback.json")["mesh_sha256"],
        "GLB 与回执不符",
    )
    target.mkdir(mode=0o700)
    with (target / "log.txt").open("x") as log:
        subprocess.run(
            [
                args.blender,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--offline-mode",
                "--threads",
                "1",
                "--python-exit-code",
                "1",
                "--python",
                str(Path(__file__).with_name("render_datum_panel.py").resolve()),
                "--",
                str(source_file),
                str(target),
            ],
            check=True,
            timeout=360,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    report = inspect(source, target)
    with (target / "visibility.json").open("x") as f:
        json.dump(report, f, indent=2, allow_nan=False)
    for key, r in report["frames"].items():
        print(key, r["state"], r["reasons"])
    expected = {"translated", "hole_shift", "covered", "partial"}
    failed = {key for key, r in report["frames"].items() if r["state"] == "blocked"}
    check(failed == expected, "故障定位与预期不符")

    def row(k, id_):
        return next(h for h in report["frames"][k]["features"] if h["id"] == id_)

    check(
        all(
            row(k, "H01")["status"] == "occluded_or_missing"
            for k in ("covered", "partial")
        ),
        "孔位遮挡未拦截",
    )
    check(
        row("covered", "H01")["visible_area_ratio"] < 0.01
        and 0.01 < row("partial", "H01")["visible_area_ratio"] < 0.8,
        "遮挡范围不一致",
    )
    check(
        row("hole_shift", "H02")["status"] == "displaced"
        and abs(row("hole_shift", "H02")["offset_px"] - 8) < 0.5,
        "局部偏移量不符",
    )
    check(
        all(
            abs(r["offset_px"] - 10) < 0.5
            for r in report["frames"]["translated"]["features"]
        ),
        "面板整体偏移量不符",
    )
    check(
        not report["frames"]["symmetric"]["handedness_verified"], "对称轮廓不能推断手性"
    )


if __name__ == "__main__":
    main()
