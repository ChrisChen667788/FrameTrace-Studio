"""HTTP boundary. Localhost only. One server and one worker per workspace."""

import io
import json
import os
import re
import subprocess
import tempfile
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import ValidationError
from pypdf import PdfReader
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import cad, desk, film, handoff, industrial, workbench
from .photo import Photos
from .projects import Project, adjust, extract, sample, validate_change
from .store import Stale, Store
from .version import VERSION

BASE = Path(__file__).resolve().parents[1]
UI = BASE / "client" / "release"


def create_app(root):
    @asynccontextmanager
    async def lifespan(app):
        nonlocal store, photos
        store = Store(root, build_samples=os.getenv("FT_DEMO_BUILDS") != "manual")
        photos = Photos(store)
        try:
            yield
        finally:
            photos.queue.shutdown()
            store.close()

    store = photos = None
    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
    )

    @app.middleware("http")
    async def local(req: Request, call_next):
        if (
            req.headers.get("sec-fetch-site") == "cross-site"
            and req.url.path.startswith("/api/")
        ) or (
            req.method not in ("GET", "HEAD")
            and req.headers.get("x-frametrace") != "local"
        ):
            return JSONResponse({"detail": "仅限本机工作台操作"}, status_code=403)
        limit = (
            100
            if req.url.path.startswith("/api/studio/") and "/run/" in req.url.path
            else 42
        )
        if int(req.headers.get("content-length", 0)) > limit * 1024**2:
            return JSONResponse({"detail": "文件过大"}, status_code=413)
        res = await call_next(req)
        if 200 <= res.status_code < 300 and req.url.path.startswith("/api/"):
            from starlette.concurrency import run_in_threadpool

            from .egress8 import outgoing

            try:
                await run_in_threadpool(outgoing, store, req)
            except (ValueError, KeyError) as e:
                res = JSONResponse({"detail": str(e)}, status_code=403)
        res.headers["X-Content-Type-Options"] = "nosniff"
        res.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; connect-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
        )
        res.headers["Cache-Control"] = "no-store"
        return res

    @app.exception_handler(ValueError)
    @app.exception_handler(RequestValidationError)
    @app.exception_handler(KeyError)
    async def handle(req, exc):
        if isinstance(exc, KeyError):
            return JSONResponse({"detail": "工程或文件不存在"}, status_code=404)
        msg = str(exc)
        if isinstance(exc, (ValidationError, RequestValidationError)):
            e = exc.errors()[0]
            msg = (
                ".".join(map(str, e["loc"]))
                + " "
                + e["msg"].removeprefix("Value error, ")
            )
        return JSONResponse(
            {"detail": msg}, status_code=409 if isinstance(exc, Stale) else 422
        )

    from . import production_lab, review_lab, score
    from .production_plus import gateway as plus
    from .production_workshop import gateway as workshop

    production_lab.attach(app, lambda: store)
    plus.attach(app, lambda: store)
    workshop.attach(app, lambda: store)
    review_lab.attach(app, lambda: store)
    score.attach(app, lambda: store)

    @app.get("/api/cg/stage")
    def cg_stage():
        from .cg_board import stage_catalog

        return stage_catalog()

    @app.get("/api/cg/next")
    def cg_next():
        from .cg_board import next_catalog

        return next_catalog()

    @app.get("/api/cg/production")
    def cg_production():
        from .cg_board import production_catalog

        return production_catalog()

    @app.get("/api/cg/catalog")
    def cg_catalog():
        from .cg_board import catalog

        return catalog()

    @app.get("/api/projects")
    def index():
        return store.listing()

    @app.post("/api/new")
    def new(
        kind: Annotated[str, Form()],
        title: Annotated[str, Form()] = "",
        text: Annotated[str, Form()] = "",
        file: UploadFile | None = None,
    ):
        title = title.strip()
        if kind in ("heat", "panel", "flange", "sleeve", "rail"):
            p = sample(kind)
            if title:
                p = Project.model_validate({**p.model_dump(), "title": title})
        elif kind == "drawing":
            if not file:
                raise ValueError("请提供本工具导出的 SVG 或参数 JSON")
            raw = file.file.read(500001)
            if len(raw) > 500000:
                raise ValueError("图纸超过 500 KB")
            params = (
                cad.read_drawing(raw)
                if raw.lstrip().startswith(b"<")
                else cad.loads_params(raw)
            )
            p = Project(kind="cad", title=title or "导入零件", params=params)
        elif kind == "film":
            pages = [text]
            if file:
                raw = file.file.read(8000001)
                if len(raw) > 8000000:
                    raise ValueError("原文文件不能超过 8 MB")
                if raw.startswith(b"%PDF"):
                    try:
                        pdf = PdfReader(io.BytesIO(raw))
                        if len(pdf.pages) > 20:
                            raise ValueError()
                        pages = [page.extract_text() for page in pdf.pages]
                    except Exception as e:
                        raise ValueError("请提供最多 20 页的未加密文字 PDF") from e
                    if any(not t.strip() for t in pages):
                        raise ValueError("存在未读到文字的页面，请核对后转写导入")
                else:
                    try:
                        pages = [raw.decode("utf-8-sig")]
                    except UnicodeError as e:
                        raise ValueError("请提供 UTF-8 文本或文字 PDF") from e
            p = extract(title or "技术讲解", pages)
        else:
            raise ValueError("未知项目类型")
        pid = store.create(p)
        return store.view(pid)

    @app.get("/api/p/{pid}")
    def view(pid: str):
        return store.view(pid)

    @app.put("/api/p/{pid}/{v}")
    def save(pid: str, v: int, p: Project):
        _, old = store.read(pid, v)
        store.save(
            pid,
            v,
            validate_change(old, p),
            "修改尺寸" if p.kind == "cad" else "编辑分镜或母版",
        )
        return store.view(pid)

    @app.post("/api/p/{pid}/{v}/{action}/{num}")
    def operation(pid: str, v: int, action: str, num: int):
        if action == "restore":
            store.save(pid, v, store.read(pid, num)[1], f"恢复 R{num}")
        elif action == "heat":
            store.save(
                pid, v, adjust(store.read(pid, v)[1], num), f"热容流率改为 {num} kW/K"
            )
        else:
            raise KeyError()
        return store.view(pid)

    @app.post("/api/p/{pid}/{v}/build")
    def build(pid: str, v: int):
        store.submit(pid, v)
        return store.view(pid)

    @app.post("/api/p/{pid}/asset")
    def upload(pid: str, file: UploadFile):
        store.read(pid)
        return store_asset(pid, proxy(file))

    def proxy(file):
        folder = store.root
        folder.mkdir(parents=True, exist_ok=True)
        buf = file.file.read(40 * 1024**2 + 1)
        if len(buf) > 40 * 1024**2:
            raise ValueError("限 40 MB 内的单个素材")
        try:
            if buf[4:8] == b"ftyp":
                with tempfile.TemporaryDirectory(dir=folder) as td:
                    td = Path(td)
                    (td / "in.mp4").write_bytes(buf)
                    subprocess.run(
                        [
                            "ffmpeg",
                            "-v",
                            "error",
                            "-protocol_whitelist",
                            "file",
                            "-f",
                            "mov",
                            "-i",
                            str(td / "in.mp4"),
                            "-an",
                            "-t",
                            "120",
                            "-vf",
                            "scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2",
                            "-r",
                            "24",
                            "-c:v",
                            "libx264",
                            "-pix_fmt",
                            "yuv420p",
                            str(td / "proxy.mp4"),
                        ],
                        timeout=100,
                        check=True,
                    )
                    buf = (td / "proxy.mp4").read_bytes()
                    ext = ".mp4"
            else:
                with Image.open(io.BytesIO(buf), formats=("JPEG", "PNG", "WEBP")) as im:
                    if im.width * im.height > 32_000_000:
                        raise ValueError()
                    im.thumbnail((2560, 2560))
                    b = io.BytesIO()
                    im = im.convert("RGB")
                    im.info.clear()
                    im.save(b, "PNG")
                    buf = b.getvalue()
                    ext = ".png"
        except Exception as e:
            raise ValueError("请换用可解码的图片或 MP4 短片") from e
        return buf, ext

    def store_asset(pid, result):
        buf, ext = result
        folder = store.root / pid / "assets"
        folder.mkdir(parents=True, exist_ok=True)
        key = sha256(buf).hexdigest() + ext
        (folder / key).write_bytes(buf)
        return {"key": key}

    @app.get("/api/p/{pid}/ref/{key}")
    def reference(pid: str, key: str):
        store.read(pid)
        if not re.fullmatch(r"[a-f0-9]{64}\.png", key):
            raise KeyError()
        path = store.root / pid / "assets" / key
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != key[:64]:
            raise KeyError()
        return FileResponse(path, media_type="image/png")

    @app.post("/api/p/{pid}/{v}/explain")
    def explain(pid: str, v: int, file: UploadFile):
        version, p = store.read(pid)
        if v != version or p.kind != "cad":
            raise Stale("请从当前资产版本创建讲解")
        receipt = store.root / pid / str(v) / "inspection.json"
        if not receipt.is_file():
            raise ValueError("请先生成模型")
        if p.reference and len(p.pins) < len(p.params) - 2:
            raise ValueError("原图尚有尺寸未定位，请先完成对照")
        info = json.loads(receipt.read_text())
        n = info["hole_count"]
        w, h, d = info["dimensions_mm"]
        body = f"标称包围尺寸为 {w:g} × {h:g} × {d:g} mm，含 {n} 个直通安装孔。"
        new = extract(p.title, [body])
        s = new.shots[0]
        s.title = "零件外形与孔位"
        s.source = f"STEP · {pid[:8]} / R{v}"
        s.narration = f"零件厚度为 {d:g} 毫米，带有 {n} 个安装孔。"
        data = proxy(file)
        if data[1] != ".png":
            raise ValueError("请提供 PNG 视角")
        dest = store.create(new)
        s.asset = store_asset(dest, data)["key"]
        store.save(dest, 1, new, "关联零件视图")
        return store.view(dest)

    @app.api_route("/api/p/{pid}/{v}/photo", methods=["GET", "POST"])
    def photo(req: Request, pid: str, v: int):
        return photos.status(pid, v, req.method == "POST")

    @app.get("/api/identity")
    def identity():
        return {"app": "FrameTrace", "version": VERSION}

    @app.get("/api/files/{pid}/{v}/{name}")
    def fetch(pid: str, v: int, name: str):
        store.read(pid, v)
        with store.tx() as db:
            if not db.execute(
                "select 1 from build where pid=? and v=? and status='ready'", (pid, v)
            ).fetchone():
                raise KeyError()
        directory = store.root / pid / str(v)
        if name in (
            "movie.mp4",
            "poster.jpg",
            "studio.png",
            "photo.json",
            "model.glb",
            "drawing.svg",
            "bundle.zip",
            "inspection.json",
            "model.step",
            "parameters.json",
            "quality.json",
            "captions.srt",
            "cuts.csv",
            "captions.vtt",
            "chapters.vtt",
            "narration.wav",
            "contact.jpg",
            "script.md",
            "project.json",
        ):
            path = directory / name
        elif re.fullmatch(r"S\d\d\.mp4", name):
            path = directory / "shots" / name
        else:
            raise KeyError()
        if not path.is_file():
            raise KeyError()
        return FileResponse(
            path,
            media_type={
                "glb": "model/gltf-binary",
                "srt": "text/plain",
                "step": "application/step",
            }.get(name.split(".")[-1]),
        )

    from . import changes8, director, egress8, platform_next
    from .advisor import service as advisor

    for ext in (
        advisor,
        director,
        changes8,
        platform_next,
        egress8,
        desk,
        film,
        industrial,
        handoff,
        workbench,
    ):
        ext.mount(app, lambda: store)
    if UI.exists():
        app.mount("/", StaticFiles(directory=UI, html=True))
    return app


from .continuity import selected_root

app = create_app(selected_root(os.getenv("FT_HOME", BASE / "workspace")))
