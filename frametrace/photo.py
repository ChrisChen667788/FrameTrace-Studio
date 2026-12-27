"""Optional still from a checked, locally generated mesh. Never accept user scripts."""

import json, os, shutil, subprocess, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock
from PIL import Image
from .package import digest
from .store import Stale

SCRIPT = Path(__file__).with_name("studio.py")


class Photos:
    def __init__(self, store):
        self.store = store
        self.queue = ThreadPoolExecutor(max_workers=1)
        self.active = {}
        self.lock = Lock()
        self.binary = (
            shutil.which("blender")
            or "/Applications/Blender.app/Contents/MacOS/Blender"
        )

    def status(self, pid, v, start=False):
        version, p = self.store.read(pid)
        if version != v:
            raise Stale("已有新版本，请切换到最新版本")
        if p.kind != "cad":
            raise ValueError("请先选择零件")
        if p.reference and len(p.pins) < len(p.params) - 2:
            raise ValueError("请先在对照页定位全部尺寸并保存")
        path = self.store.root / pid / str(v)
        if not (path / "inspection.json").is_file():
            raise ValueError("请先生成并核验模型")
        with self.lock:
            if (path / "studio.png").is_file():
                return dict(status="ready")
            if not Path(self.binary).is_file():
                raise ValueError("未检测到 Blender，仍可导出 GLB")
            task = self.active.get(path)
            if task and not task.done():
                return dict(status="running")
            if not start:
                if task and task.exception():
                    raise ValueError("棚拍渲染失败，请检查本机 Blender 和剩余空间")
                return dict(status="idle")
            if sum(not f.done() for f in self.active.values()) >= 2:
                raise ValueError("已有两个棚拍任务，请稍后重试")
            self.active[path] = self.queue.submit(self.render, path)
            return dict(status="running")

    def render(self, path):
        mesh = path / "model.glb"
        proof = json.loads((path / "inspection.json").read_bytes())
        if not proof["passed"] or digest(mesh) != proof["sha256"]["model.glb"]:
            raise ValueError("预览模型与回执不符")
        with tempfile.TemporaryDirectory(dir=path) as tmp:
            png = Path(tmp) / "product.png"
            with (path / "studio.log").open("wb") as log:
                subprocess.run(
                    [
                        self.binary,
                        "-b",
                        "--factory-startup",
                        "--disable-autoexec",
                        "-t",
                        "4",
                        "--python-exit-code",
                        "2",
                        "-P",
                        str(SCRIPT),
                        "--",
                        str(mesh),
                        str(png),
                    ],
                    stdout=log,
                    stderr=log,
                    check=True,
                    timeout=900,
                    env={
                        k: v
                        for k, v in os.environ.items()
                        if k
                        in {
                            "HOME",
                            "LANG",
                            "PATH",
                            "TMPDIR",
                            "USER",
                            "LC_ALL",
                            "SYSTEMROOT",
                        }
                    },
                )
            with Image.open(png) as image:
                if image.size != (1600, 1200):
                    raise ValueError("输出画幅不符")
                image.verify()
            (path / "photo.json").write_text(
                json.dumps(
                    dict(
                        mesh_sha256=digest(mesh),
                        recipe_sha256=digest(SCRIPT),
                        png_sha256=digest(png),
                    ),
                    indent=2,
                )
            )
            png.rename(path / "studio.png")
