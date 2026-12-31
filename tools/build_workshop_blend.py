"""Rebuild the 401/461 reference scene from public workshop inputs in a fresh folder."""

from __future__ import annotations

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from frametrace.production_workshop import execute, feature

TRACK = {
    "fps": 24,
    "keys": [
        {"frame": 0, "p": [0, 1, 8], "v": [0, 0, 0]},
        {"frame": 48, "p": [4, 4, 5], "v": [2, 0, -1]},
        {"frame": 96, "p": [9, 2, 3], "v": [0, 0, 0]},
    ],
}


def stage(root):
    for count in (6, 9):
        task = feature(401)
        _, files = execute(task, task.example | {"count": count})
        folder = root / f"{count}H"
        folder.mkdir()
        for name in (
            "parameters.json",
            "part.glb",
            "part.step",
            "part.json",
            "dimensions.csv",
        ):
            (folder / name).write_bytes(files[name])
    _, files = execute(feature(461), TRACK)
    for name in ("camera-input.json", "rail.gltf", "rail.csv"):
        (root / name).write_bytes(files[name])


def rebuild(output: Path, blender: str):
    if os.path.lexists(output):
        raise FileExistsError(f"需要新目录，保留已有内容 {output}")
    tools = Path(__file__).resolve().parent
    base = [blender, "-b", "--factory-startup", "--disable-autoexec", "-t", "4"]
    script = ["--python-exit-code", "2", "-P"]
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        root = Path(folder).resolve()
        stage(root)
        # Only this invocation's generated assets reach the native importer.
        subprocess.run(
            [*base, *script, tools / "_workshop_stage.py", "--", root],
            check=True,
            timeout=300,
        )
        scene = root / "FT401-461.blend"
        if not scene.is_file():
            raise RuntimeError("未生成 Blender 文件")
        checked = subprocess.run(
            [
                *base,
                scene,
                *script,
                tools / "check_workshop_blend.py",
                "--",
                root / "camera-input.json",
            ],
            check=True,
            timeout=180,
            stdout=subprocess.PIPE,
            text=True,
        )
        markers = [
            line
            for line in checked.stdout.splitlines()
            if line.startswith("FT401_461 ")
        ]
        if len(markers) != 1:
            raise RuntimeError("未收到本机复开结果")
        report = markers[0].removeprefix("FT401_461 ")
        (root / "scene-check.json").write_text(report + "\n", encoding="utf-8")
        output.mkdir()
        for item in root.iterdir():
            item.rename(output / item.name)
        print(report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="现有父目录下尚未创建的文件夹")
    parser.add_argument("--blender", default="blender")
    args = parser.parse_args()
    rebuild(args.destination.absolute(), args.blender)


if __name__ == "__main__":
    main()
