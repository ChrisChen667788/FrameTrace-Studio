"""Dedicated team protocol. An operator's desktop is never a remote identity endpoint."""

from fastapi import Request, Response, Body, APIRouter, HTTPException
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
import base64
from .enterprise8 import collab as c


def credential(req):
    scheme, _, token = req.headers.get("authorization", "").partition(" ")
    if scheme != "Bearer":
        raise HTTPException(401, "请提供团队凭证")
    try:
        return c.decode(token)
    except ValueError as e:
        raise HTTPException(401, "凭证格式错误") from e


def invoke(fn, *args):
    try:
        return fn(*args)
    except (KeyError, TypeError, IndexError, OverflowError) as e:
        raise HTTPException(422, "请检查参数名称和类型") from e
    except ValueError as e:
        raise HTTPException(
            409 if any(x in str(e) for x in ("冲突", "变化", "租约", "版本")) else 403,
            str(e) if type(e) == ValueError else "输入不符",
        ) from e


def mount_team(app, get_store, authority=None):
    authorize = authority.principal if authority else credential
    router = APIRouter(prefix="/api/team/{tenant}/{pid}/{v}")

    @router.get("/state")
    def state(req: Request, tenant: str, pid: str, v: int, cursor: int = 0):
        return invoke(
            c.state,
            get_store(),
            invoke(c.scope, tenant, pid, v),
            authorize(req),
            cursor,
        )

    @router.post("/command")
    def command(req: Request, tenant: str, pid: str, v: int, body: dict):
        return invoke(
            c.command,
            get_store(),
            invoke(c.scope, tenant, pid, v),
            authorize(req),
            body,
        )

    def accept(req: Request, tenant: str, pid: str, v: int):
        raw = invoke(
            c.accept, get_store(), invoke(c.scope, tenant, pid, v), credential(req)
        )
        return {"card": base64.b64encode(raw).decode()}

    if authority is None:
        router.post("/accept")(accept)

    @router.post("/jobs/{job}/commit")
    def commit(
        req: Request,
        tenant: str,
        pid: str,
        v: int,
        job: str,
        version: int,
        seconds: float | None = None,
        body: bytes = Body(media_type="application/octet-stream"),
    ):
        return invoke(
            c.commit,
            get_store(),
            invoke(c.scope, tenant, pid, v),
            authorize(req),
            job,
            req.headers.get("x-lease", ""),
            version,
            body,
            seconds,
        )

    @router.get("/jobs/{job}/media")
    def media(req: Request, tenant: str, pid: str, v: int, job: str):
        data, meta = invoke(
            c.media, get_store(), invoke(c.scope, tenant, pid, v), authorize(req), job
        )
        ext = "step" if meta["kind"] == "cad" else "mp4"
        return Response(
            data,
            media_type="application/step" if ext == "step" else "video/mp4",
            headers={
                "Content-Disposition": 'attachment; filename="result.' + ext + '"',
                "X-Content-SHA256": meta["sha"],
            },
        )

    app.include_router(router)


def mount(app, get_store):
    from .enterprise8.speech import action

    mount_team(app, get_store)
    from .enterprise8.compose import swap

    @app.post("/api/candidate/{pid}/{v}/{op}")
    def candidate(pid: str, v: int, op: str, body: dict):
        return invoke(swap, get_store(), pid, v, op, body)

    @app.post("/api/assistant/{pid}/{v}/{op}")
    def assistant(pid: str, v: int, op: str, body: dict):
        return invoke(action, get_store(), pid, v, op, body)


def isolated(store, *, authority=None, hostname=None):
    """Separate surface exposing only authenticated collaboration. Never mount legacy routes here."""
    from fastapi import FastAPI
    from starlette.middleware.trustedhost import TrustedHostMiddleware

    app = FastAPI(
        docs_url=None, openapi_url=None, redoc_url=None, redirect_slashes=False
    )
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[hostname]
        if authority
        else ["localhost", "127.0.0.1", "testserver"],
    )

    @app.exception_handler(RequestValidationError)
    async def validation_error(req, err):
        return JSONResponse({"detail": "参数格式错误"}, status_code=422)

    @app.middleware("http")
    async def local(req: Request, call_next):
        if authority and (
            req.scope["scheme"] != "https" or not req.scope["state"].get("peer_cert")
        ):
            return JSONResponse({"detail": "需要双向 TLS"}, status_code=401)
        if req.headers.get("sec-fetch-site") == "cross-site" or (
            req.method != "GET"
            and req.headers.get("x-frametrace") != ("fleet" if authority else "local")
        ):
            return JSONResponse({"detail": "仅限受信客户端"}, status_code=403)
        if req.method == "POST":
            if (
                req.headers.get("transfer-encoding")
                or len(req.headers.getlist("content-length")) != 1
            ):
                return JSONResponse({"detail": "请求长度无效"}, status_code=413)
            size = req.headers.get("content-length", "")
            cap = 24 * 1024**2 if req.url.path.endswith("/commit") else 32768
            if not (size.isdigit() and len(size) < 10 and int(size) <= cap):
                return JSONResponse({"detail": "请提供有效文件长度"}, status_code=413)
        res = await call_next(req)
        res.headers["Cache-Control"] = "no-store"
        res.headers["X-Content-Type-Options"] = "nosniff"
        return res

    mount_team(app, lambda: store, authority)
    return app
