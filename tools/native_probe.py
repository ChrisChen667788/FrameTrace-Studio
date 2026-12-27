"""Local native-browser smoke test. Run on a machine with the compiled studio.
The temporary UI and the sample workspace must be separate from the live service.
"""

import argparse
import asyncio
import json
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import webbrowser
from pathlib import Path

import uvicorn
from fastapi import Request
from fastapi.responses import JSONResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace import app as studio


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--ui", type=Path, default=studio.UI)
    cli.add_argument("--port", type=int, default=8852)
    cli.add_argument("--safari", action="store_true")
    cli.add_argument(
        "--fixture",
        type=Path,
        help="An idle, disposable sample workspace. This tool copies it.",
    )
    cli.add_argument(
        "--ax", type=Path, help="Optional compiled safari_ax.swift on macOS"
    )
    args = cli.parse_args()
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.exists():
        raise SystemExit("Choose a new report path")
    with tempfile.TemporaryDirectory(prefix="ft-native-") as folder:
        work = Path(folder)
        ui = work / "release"
        shutil.copytree(args.ui, ui)
        if args.fixture:
            shutil.copytree(args.fixture, work / "sample")
        studio.UI = ui
        token = secrets.token_hex(15)
        title = "FT-Safari-" + secrets.token_hex(5) if args.ax and args.safari else ""
        (ui / "test.js").write_text(
            "const inspectionTitle="
            + json.dumps(title)
            + ";\n"
            + Path(__file__).with_name("native_probe.js").read_text()
        )
        html = (
            (ui / "index.html")
            .read_text()
            .replace("</body>", '<script type="module" src="/test.js"></script></body>')
        )
        (ui / (token + ".html")).write_text(html)
        app = studio.create_app(work / "sample")
        origin = f"http://127.0.0.1:{args.port}"
        server = uvicorn.Server(
            uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning")
        )

        @app.middleware("http")
        async def receive(req: Request, call_next):
            if (
                title
                and req.method == "POST"
                and req.url.path == "/" + token + "/ax"
                and req.headers.get("origin") == origin
                and req.headers.get("x-frametrace") == "local"
            ):
                try:
                    run = await asyncio.to_thread(
                        subprocess.run,
                        [args.ax, title],
                        capture_output=True,
                        timeout=12,
                        check=False,
                    )
                    return JSONResponse(
                        json.loads(run.stdout)
                        if run.returncode == 0
                        else {"code": run.returncode}
                    )
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    return JSONResponse({"error": "probe unavailable"})
            if req.method == "POST" and req.url.path == "/" + token + "/result":
                if (
                    req.headers.get("origin") != origin
                    or req.headers.get("x-frametrace") != "local"
                    or int(req.headers.get("content-length", "0")) > 65536
                ):
                    return JSONResponse({}, 403)
                report = await req.json()
                if (
                    not isinstance(report, dict)
                    or not isinstance(report.get("steps"), list)
                    or args.out.exists()
                ):
                    return JSONResponse({}, 409)
                with args.out.open("x") as output:
                    json.dump(report, output, ensure_ascii=False, indent=2)
                threading.Timer(
                    1.5, lambda: setattr(server, "should_exit", True)
                ).start()
                return JSONResponse({"saved": True})
            res = await call_next(req)
            print(
                req.method,
                res.status_code,
                "api" if req.url.path.startswith("/api") else Path(req.url.path).suffix,
                flush=True,
            )
            return res

        def launch():
            if not server.started:
                if not server.should_exit:
                    timer = threading.Timer(0.4, launch)
                    timer.daemon = True
                    timer.start()
                return
            url = origin + "/" + token + ".html"
            if args.safari:
                subprocess.run(["/usr/bin/open", "-a", "Safari", url], check=True)
            else:
                webbrowser.open_new_tab(url)

        launch()
        timer = threading.Timer(220, lambda: setattr(server, "should_exit", True))
        timer.daemon = True
        timer.start()
        server.run()
        if not args.out.exists():
            raise SystemExit("No receipt. Do not claim a pass.")
        result = json.loads(args.out.read_text())
        print(result)
        if args.safari and (
            "Version/" not in result.get("ua", "")
            or "Safari/" not in result.get("ua", "")
        ):
            raise SystemExit("Native Safari not confirmed")
        if args.ax and not result.get("ax", {}).get("focus"):
            raise SystemExit("AX focus not confirmed")
        if result.get("error") or result.get("errors") or not result.get("complete"):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
