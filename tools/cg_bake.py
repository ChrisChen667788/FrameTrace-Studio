"""Prepare a new SPH-driven Blender assembly. Do not mutate the approved template or previous study."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from frametrace.fusion import LENGTH, moment, particle_types, sha
from frametrace.storage_profile import storage_root
from tools.cg_fluid import replay, write

HERE = Path(__file__).resolve().parent


def fit(template, trial, dest):
    prior = json.loads((template / "work/preview/frames.json").read_bytes())
    if len(prior) != LENGTH or any(
        r["frame"] != i or r["tick"] != moment(i)[2] for i, r in enumerate(prior, 1)
    ):
        raise ValueError("template frame map mismatch")
    doc = json.loads((trial / "coupled.json").read_bytes())
    particle_types(doc)
    dense = {
        int(k): v for k, v in json.loads((trial / "dense.json").read_bytes()).items()
    }
    replayed = replay(doc, dense)
    if json.loads(json.dumps(replayed, allow_nan=False)) != json.loads(
        (trial / "replay.json").read_bytes()
    ):
        raise ValueError(
            "Stored shot map does not match the source and integration ticks"
        )
    if len(replayed) != 720:
        raise ValueError("missing shots")
    for base, patch in zip(prior[480:1200], replayed, strict=True):
        if base["frame"] != patch["frame"]:
            raise ValueError("frame slip")
        base.update(patch)
    dest.mkdir(mode=0o700)
    for d in ("work/preview", "work/cycles", "review", "physics", "logs"):
        (dest / d).mkdir(parents=True)
    for source, name in [
        (template / "physics/finish.json", "physics/finish.json"),
        (trial / "coupled.json", "physics/input.json"),
    ]:
        shutil.copyfile(source, dest / name)
    write(
        dest / "physics/ticks.json",
        {
            "source": sha(dest / "physics/input.json"),
            "positions": dense,
            "radii": [p["r"] for p in doc["frames"][0]["particles"]],
        },
    )
    write(dest / "work/preview/reproject.json", prior)
    # Same plant mesh, new charge and new camera. Keeping binary copies allows independent replay.
    for name in ["static.bin", "drive.bin", "shell.bin", "drum.bin", "triangles.json"]:
        src = template / "work/preview" / name
        dst = dest / "work/preview" / name
        shutil.copyfile(src, dst)
        if sha(src) != sha(dst):
            raise OSError("mesh copy mismatch")
    write(
        dest / "review/references.json",
        {
            "previous": sha(template / "work/preview/frames.json"),
            "input": sha(dest / "physics/input.json"),
            "trajectory": sha(trial / "dense.json"),
            "broken": doc["stats"]["broken"],
            "fragments": doc["stats"]["fragments"],
            "calibrated": False,
        },
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("template", type=Path)
    p.add_argument("trial", type=Path)
    p.add_argument("dest", type=Path)
    p.add_argument("--expected", required=True)
    p.add_argument("--blender", default="blender")
    a = p.parse_args()
    master = a.template / "work/input.blend"
    if sha(master) != a.expected:
        p.error("unverified master")
    base = storage_root()
    if base and base / "projects" not in a.dest.resolve().parents:
        p.error("choose a new directory on the project disk")
    fit(a.template, a.trial, a.dest)
    native = a.dest / "work/湿磨装配.blend"
    skin = a.dest / "work/湿磨装配-材质细化.blend"
    for stage, scene, script, args in [
        ("bake", master, "blender_cg_bake", [a.dest]),
        ("finish", native, "blender_fusion_finish", [skin]),
        ("verify", skin, "blender_fusion_project", [a.dest, "verify"]),
    ]:
        with (a.dest / "logs" / f"{stage}.log").open("xb") as log:
            subprocess.run(
                [
                    "nice",
                    "-n",
                    "8",
                    a.blender,
                    "-b",
                    "--factory-startup",
                    "--disable-autoexec",
                    scene,
                    "--python-exit-code",
                    "2",
                    "-P",
                    HERE / (script + ".py"),
                    "--",
                    *args,
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
                check=True,
            )
    print(skin, sha(skin))


if __name__ == "__main__":
    main()
