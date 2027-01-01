"""Bake and reopen one mill study. Only load a trusted assembly with its expected SHA-256."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from frametrace.fusion import LENGTH, prepare, sha
from frametrace.process_shot import photo_settings
from frametrace.storage_profile import output_path

TOOLS = Path(__file__).resolve().parent


def assemble(root, master, expected, cache, finish, blender):
    """Do not overwrite an old project. Keep logs and failed attempts for diagnosis."""
    if len(expected) != 64 or sha(master) != expected:
        raise ValueError("装配工程与提供的摘要不一致")
    photo_settings(json.loads(finish.read_bytes()))
    executable = shutil.which(blender)
    if not executable:
        raise FileNotFoundError("未找到 Blender")
    root = root.absolute()
    root.mkdir(mode=0o700)
    for path in ["physics", "logs", "tmp", "work/preview", "work/cycles", "review"]:
        (root / path).mkdir(parents=True, mode=0o700)
    for src, filename in [
        (master, "work/input.blend"),
        (finish, "physics/finish.json"),
        (cache, "physics/input.json"),
    ]:
        shutil.copyfile(src, root / filename)
        if sha(root / filename) != (expected if src == master else sha(src)):
            raise ValueError("输入文件复制前后不一致")
    env = os.environ.copy()
    env.update(
        TMPDIR=str(root / "tmp"),
        TEMP=str(root / "tmp"),
        TMP=str(root / "tmp"),
        PYTHONDONTWRITEBYTECODE="1",
    )

    def run(stage, cmd):
        with (root / "logs" / f"{stage}.log").open("xb") as file:
            subprocess.run(
                cmd, check=True, env=env, stdout=file, stderr=subprocess.STDOUT
            )

    source = root / "physics/input.json"
    samples, gap_m = prepare(source, root / "physics/ticks.json")
    run(
        "surface",
        [
            sys.executable,
            "-B",
            "-m",
            "frametrace.mill_surface",
            str(source),
            str(root / "physics/surface.json"),
        ],
    )
    project = root / "work/湿磨装配.blend"
    for phase in ["export", "build", "verify"]:
        script = TOOLS / (
            "blender_fusion.py" if phase == "export" else "blender_fusion_project.py"
        )
        scene = project if phase == "verify" else root / "work/input.blend"
        command = [
            executable,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            str(scene),
            "--python-exit-code",
            "2",
            "-P",
            str(script),
            "--",
            str(root),
        ]
        if phase != "export":
            command.append(phase)
        run(phase, command)
    frames = json.loads((root / "review/geometry.json").read_bytes())
    if len(frames) != LENGTH or any(
        v["frame"] != i or not 0 <= v["error_m"] <= 1e-5
        for i, v in enumerate(frames, 1)
    ):
        raise ValueError("复开帧数或几何记录异常")
    report = {
        "frames": len(frames),
        "samples": samples,
        "gap_m": gap_m,
        "assembly": expected,
        "geometry_max_error_m": max(v["error_m"] for v in frames),
        "accepted": False,
        "calibrated": False,
    }
    hashes = {
        str(p.relative_to(root)): sha(p)
        for d in ["physics", "work", "review"]
        for p in sorted((root / d).rglob("*"))
        if p.is_file()
    }
    with (root / "receipt.json").open("x") as file:
        json.dump(
            {**report, "sha256": hashes},
            file,
            indent=2,
            ensure_ascii=False,
            allow_nan=False,
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--master", required=True, type=Path, help="可信的本例球磨机母工程"
    )
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--cache", required=True, type=Path)
    parser.add_argument("--finish", required=True, type=Path)
    parser.add_argument("--blender", default="blender")
    parser.add_argument(
        "--out", type=Path, help="必须为新目录。省略时使用已配置的项目盘"
    )
    args = parser.parse_args()
    root = output_path(parser, args.out, "projects", "fusion")
    print(root, flush=True)
    print(
        json.dumps(
            assemble(
                root, args.master, args.sha256, args.cache, args.finish, args.blender
            )
        )
    )


if __name__ == "__main__":
    main()
