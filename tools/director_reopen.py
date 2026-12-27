"""Exercise the installed application through its HTTP ASGI boundary, with no listening port.

Examples (use the interpreter corresponding to the source tree):

    .venv/bin/python tools/director_reopen.py --runs 3 --out checks.json
    INSTALL/.venv/bin/python tools/director_reopen.py --source-root INSTALL --runs 1 --no-voice

The tool creates a temporary workspace under the selected source root, then removes it.
On macOS it runs in a network-denying sandbox by default. On other platforms the Python
audit hook still rejects Internet sockets, but OS-level isolation must be verified separately.
Only synthetic PDF pages are accepted. No account, voice subscription or cloud API is used.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

FIRST, OLD, NEW = "Inlet 30 C", "Outlet 40 C", "Outlet 35 C"
NOTE = "合成教学修订单 R2，入口不变，冷侧温升按 5 K 重算。原件保留，需复核。"
ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = (
    "project.json",
    "quality.json",
    "script.md",
    "captions.srt",
    "captions.vtt",
    "movie.mp4",
    "S01.mp4",
    "S02.mp4",
)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def lesson():
    """Create a two-page PDF with extractable text and actual per-page resources."""
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    face = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    ref = writer._add_object(face)
    for line in (FIRST, OLD):
        page = writer.add_blank_page(width=595, height=842)
        page[NameObject("/Resources")] = DictionaryObject(
            {NameObject("/Font"): DictionaryObject({NameObject("/F1"): ref})}
        )
        content = DecodedStreamObject()
        content.set_data(f"BT /F1 16 Tf 50 720 Td ({line}) Tj ET".encode("ascii"))
        page[NameObject("/Contents")] = writer._add_object(content)
    stream = io.BytesIO()
    writer.write(stream)
    return stream.getvalue()


def multipart(pdf):
    boundary = "ft-local-pdf-fixture"
    buf = (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="kind"\r\n\r\nfilm\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="title"\r\n\r\n换热教学\r\n'
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="lesson.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + pdf
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return buf, "multipart/form-data; boundary=" + boundary


class LocalAPI:
    """ASGI in-process client. Deliberately avoids the optional httpx test dependency."""

    def __init__(self, app):
        self.app = app
        self.requests = 0
        self.wall = {}

    async def call(self, method, path, data=None, *, as_bytes=False, expected=200):
        if isinstance(data, bytes):
            body, mime = multipart(data)
        else:
            body = b"" if data is None else json.dumps(data).encode()
            mime = "application/json"
        self.requests += 1
        scope = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.4"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "root_path": "",
            "query_string": b"",
            "server": ("localhost", 80),
            "client": ("127.0.0.1", 12345),
            "headers": [
                (b"host", b"localhost"),
                (b"x-frametrace", b"local"),
                (b"content-type", mime.encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
        sent = False
        status = None
        result = bytearray()

        async def receive():
            nonlocal sent
            if sent:
                await asyncio.Event().wait()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            elif message["type"] == "http.response.body":
                result.extend(message.get("body", b""))

        start = time.monotonic()
        await asyncio.wait_for(self.app(scope, receive, send), timeout=240)
        endpoint = (
            "/api/new"
            if path == "/api/new"
            else method + " " + ("/api/files" if "/api/files/" in path else "/api/p")
        )
        self.wall[endpoint] = max(
            self.wall.get(endpoint, 0), round(time.monotonic() - start, 3)
        )
        require(
            status == expected,
            f"{method} {path}: {status}, {result[:240].decode(errors='replace')}",
        )
        return bytes(result) if as_bytes else json.loads(result)

    async def build(self, pid, revision):
        route = f"/api/p/{pid}"
        await self.call("POST", f"{route}/{revision}/build")
        end = time.monotonic() + 240
        while time.monotonic() < end:
            view = await self.call("GET", route)
            require(view["v"] == revision, "构建期间版本发生变化")
            if view["status"] == "ready":
                return view
            require(
                view["status"] in ("running", "queued"), f"构建失败 {view['error']}"
            )
            await asyncio.sleep(0.15)
        raise TimeoutError("等待本地构建超时")

    async def files(self, pid, version):
        return {
            name: await self.call(
                "GET", f"/api/files/{pid}/{version}/{name}", as_bytes=True
            )
            for name in ARTIFACTS
        }


def frame_hashes(raw):
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-protocol_whitelist",
            "pipe",
            "-f",
            "mov",
            "-i",
            "pipe:0",
            "-map",
            "0:v:0",
            "-an",
            "-fps_mode",
            "passthrough",
            "-f",
            "framehash",
            "-hash",
            "sha256",
            "pipe:1",
        ],
        input=raw,
        capture_output=True,
        timeout=60,
        check=False,
    )
    require(
        proc.returncode == 0,
        "无法解码母片 " + proc.stderr[:200].decode(errors="replace"),
    )
    return [
        line.rsplit(",", 1)[-1].strip()
        for line in proc.stdout.decode().splitlines()
        if line and not line.startswith("#")
    ]


def inspect(view, files, expected, force_silent):
    report = json.loads(files["quality.json"])
    require(
        report == view["report"] and json.loads(files["project.json"]) == view["data"],
        "工作台与输出工程、质检报告不一致",
    )
    require(not report["release_approved"], "预演不得自动签收")
    require(sha(files["movie.mp4"]) == report["sha256"], "母片摘要不符")
    require([r["id"] for r in report["shots"]] == ["S01", "S02"], "分镜数量或顺序错误")
    for record in report["shots"]:
        require(sha(files[record["id"] + ".mp4"]) == record["sha256"], "分镜摘要不符")
    if force_silent or not report["audio"]:
        require(
            not report["audio"]
            and report["audio_status"] == "unavailable"
            and any("无声" in text and "语音" in text for text in report["warnings"])
            and report["decision"] == "review",
            "语音缺失未明确降级",
        )
    text = files["script.md"].decode()
    require(
        f"送读 · {expected}" in text and f"字幕 · {expected}" in text,
        "讲稿读词或字幕未更新",
    )
    require(f"原文 P2 · 行 1 ｜ {OLD}" in text, "摘录已偏离输入 PDF")
    for ext in ("srt", "vtt"):
        lines = files["captions." + ext].decode().splitlines()
        require(
            lines.count(FIRST) == lines.count(expected) == 1, "字幕正文或顺序不一致"
        )
        require(lines.index(FIRST) < lines.index(expected), "字幕顺序错误")
        require((OLD if expected == NEW else NEW) not in lines, "字幕出现上一版数值")
    frames = frame_hashes(files["movie.mp4"])
    require(
        len(frames) == report["frames"] == report["checks"]["verified_pts"],
        "成片帧数不符",
    )
    split = report["shots"][0]["end_frame"]
    require(
        0 < split < len(frames) and report["shots"][1]["start_frame"] == split,
        "镜头边界不连续",
    )
    if expected == NEW:
        require(
            NOTE in text and f"送读 · {OLD}" not in text, "修订场记缺失或保留过期读词"
        )
        require(
            report["rendered"] == ["S02"] and report["reused"] == ["S01"],
            "重建范围不符",
        )
        require(
            any("S02" in w and "35" in w for w in report["source_warnings"]),
            "改数未留人工复核提示",
        )
    return {
        "digests": {k: sha(v) for k, v in files.items()},
        "decoded": [
            sha("".join(segment).encode())
            for segment in (frames[:split], frames[split:])
        ],
        "fps": report["fps"],
        "frames": len(frames),
        "first_frames": split,
        "audio_status": report["audio_status"],
        "warnings": report["warnings"],
        "review": report["source_warnings"],
        "reused": report["reused"],
        "rendered": report["rendered"],
    }


def verify_change(one, two):
    require(one["first_frames"] == two["first_frames"], "第一镜时长变化")
    require(one["decoded"][0] == two["decoded"][0], "合并成片第一镜像素改变")
    require(one["decoded"][1] != two["decoded"][1], "合并成片第二镜画面未变化")
    for k in (
        "S01.mp4",
        "S02.mp4",
        "movie.mp4",
        "script.md",
        "captions.srt",
        "captions.vtt",
    ):
        require(
            (one["digests"][k] == two["digests"][k]) == (k == "S01.mp4"),
            f"{k} 修改范围不符",
        )


async def trial(root, silent):
    from frametrace.app import create_app

    app = create_app(root)
    first = LocalAPI(app)
    pdf = lesson()
    t0 = time.monotonic()
    async with app.router.lifespan_context(app):
        project = await first.call("POST", "/api/new", pdf)
        pid = project["pid"]
        require(
            project["v"] == 1 and project["data"]["voice"], "工程版本或请求语音状态异常"
        )
        shots = project["data"]["shots"]
        require([s["quote"] for s in shots] == [FIRST, OLD], "两页原文未正确导入")
        require(
            [s["source"] for s in shots] == ["原文 P1 · 行 1", "原文 P2 · 行 1"],
            "两页锚点不正确",
        )
        first_version = await first.build(pid, 1)
        one = inspect(first_version, await first.files(pid, 1), OLD, silent)
        first_elapsed = time.monotonic() - t0
        updated = copy.deepcopy(project["data"])
        second = updated["shots"][1]
        for name in ("text", "title", "narration"):
            second[name] = NEW
        second["caption"] = NEW
        second["note"] = NOTE
        path = f"/api/p/{pid}"
        bad = copy.deepcopy(updated)
        bad["shots"][1]["quote"] = NEW
        await first.call("PUT", path + "/1", bad, expected=422)
        changed = await first.call("PUT", path + "/1", updated)
        require(
            changed["v"] == 2 and changed["data"] == updated, "第二镜修改未独立保存"
        )
        two = inspect(await first.build(pid, 2), await first.files(pid, 2), NEW, silent)
        verify_change(one, two)
        edited = time.monotonic() - t0 - first_elapsed
    reopened = create_app(root)
    require(reopened is not app, "必须重建应用实例")
    second_api = LocalAPI(reopened)
    async with reopened.router.lifespan_context(reopened):
        restored = await second_api.call("GET", path)
        require(
            restored["v"] == 2
            and restored["status"] == "ready"
            and restored["data"] == updated,
            "新应用实例复开未恢复修订",
        )
        require(
            restored["data"]["shots"][0] == shots[0]
            and restored["data"]["shots"][1]["quote"] == OLD,
            "复开后锚点或第一镜变化",
        )
        for rev, record in ((1, one), (2, two)):
            files = await second_api.files(pid, rev)
            require(
                record["digests"] == {k: sha(v) for k, v in files.items()},
                "复开产物与构建时不同",
            )
        require(
            json.loads(files["quality.json"]) == restored["report"],
            "复开后丢失审阅记录",
        )
    return {
        "input_sha256": sha(pdf),
        "pages": 2,
        "shots": 2,
        "reopened": True,
        "http_requests_local": first.requests + second_api.requests,
        "max_local_seconds": {"production": first.wall, "reopen": second_api.wall},
        "revision_1": one,
        "revision_2": two,
        "voice_hidden": silent,
        "original_edit_rejected": True,
        "first_shot_unchanged": True,
        "second_shot_changed": True,
        "seconds": {
            "first_with_startup": round(first_elapsed, 3),
            "edit": round(edited, 3),
            "total": round(time.monotonic() - t0, 3),
        },
    }


def protect_network():
    events = []

    def guard(event, args):
        if event in (
            "socket.getaddrinfo",
            "socket.gethostbyname",
            "socket.gethostbyaddr",
        ) or (
            event in ("socket.connect", "socket.sendto", "socket.bind")
            and args[0].family in (socket.AF_INET, socket.AF_INET6)
        ):
            events.append(event)
            raise PermissionError(
                "Offline verification rejects Internet socket operations"
            )

    sys.addaudithook(guard)
    return events


def run(args):
    source = args.source_root.resolve(strict=True)
    sys.path.insert(0, str(source))
    attempts = protect_network()
    from frametrace import app, media

    require(
        Path(app.__file__).resolve().parent == source / "frametrace",
        "导入了非目标目录的应用",
    )
    original = os.environ.get("PATH", "")
    bins = [shutil.which(tool) for tool in ("ffmpeg", "ffprobe")]
    require(all(bins), "需要已安装的 FFmpeg 与 ffprobe")
    reports = []
    for n in range(args.runs):
        silent = args.no_voice or n == args.runs - 1 and args.runs >= 3
        with tempfile.TemporaryDirectory(
            prefix="ft-local-reopen-", dir=args.workspace_parent or source
        ) as folder:
            temp = Path(folder)
            if silent:
                selected = temp / "local-media"
                selected.mkdir()
                for path in bins:
                    try:
                        (selected / Path(path).name).symlink_to(path)
                    except OSError:
                        shutil.copyfile(path, selected / Path(path).name)
                        (selected / Path(path).name).chmod(0o700)
                os.environ["PATH"] = str(selected)
                require(not shutil.which("say"), "未能屏蔽系统语音")
            try:
                reports.append(asyncio.run(trial(temp / "studio", silent)))
            finally:
                os.environ["PATH"] = original
    require(not attempts, "发生网络访问尝试")
    return {
        "schema": "frametrace.director-reopen.v1",
        "runs": reports,
        "executions": len(reports),
        "source": source.name,
        "workspace_on_install_volume": (args.workspace_parent or source).stat().st_dev
        == source.stat().st_dev,
        "app_sha256": sha(Path(app.__file__).read_bytes()),
        "media_sha256": sha(Path(media.__file__).read_bytes()),
        "python_ip_attempts": len(attempts),
        "api_transport": "ASGI in-process",
        "sandbox": "macOS deny network*" if args.sandboxed else "Python audit only",
        "demo_builds": "manual" if os.getenv("FT_DEMO_BUILDS") == "manual" else "auto",
        "synthetic": True,
        "independent_acceptance": False,
    }


def main(*, sandboxed=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT)
    parser.add_argument("--workspace-parent", type=Path)
    parser.add_argument("--runs", type=int, choices=range(1, 11), default=3)
    parser.add_argument(
        "--no-voice", action="store_true", help="Hide local voice for every trial"
    )
    parser.add_argument(
        "--manual-demos", action="store_true", help="Only build the requested film"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    args.sandboxed = sandboxed
    if not sandboxed and sys.platform == "darwin":
        cmd = [
            "/usr/bin/sandbox-exec",
            "-p",
            "(version 1)(allow default)(deny network*)",
            sys.executable,
            "-I",
            "-B",
            "-c",
            "import runpy,sys; sys.argv.pop(0); runpy.run_path(sys.argv[0])['main'](sandboxed=True)",
            str(Path(__file__).resolve()),
            *sys.argv[1:],
        ]
        safe_env = {
            k: v
            for k, v in os.environ.items()
            if k in ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "FRAMETRACE_FONT")
        }
        raise SystemExit(subprocess.run(cmd, check=False, env=safe_env).returncode)
    require(not args.out or not args.out.exists(), "请选择新的报告路径")
    os.environ["FT_DEMO_BUILDS"] = "manual" if args.manual_demos else "auto"
    result = run(args)
    payload = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as out:
            out.write(payload)
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
