"""Offline GLB viewport benchmark using the actual Vite production component.

Requires Playwright, Chromium and the client's installed npm dependencies.
Neither the workbench server nor project data is used. Private model bytes are
provided by Playwright routing in memory, never written into the output folder.
"""

import argparse
import contextlib
import json
import os
import shutil
import struct
import subprocess
import tempfile
import zipfile
from io import BytesIO
from pathlib import Path

from playwright.sync_api import sync_playwright

SOURCE = Path(__file__).resolve().parents[1]


def build(tmp, rev):
    (tmp / "node_modules").symlink_to(
        (SOURCE / "client/node_modules").resolve(), target_is_directory=True
    )
    if rev:
        buf = subprocess.check_output(
            ["git", "archive", "--format=zip", rev, "client"], cwd=SOURCE
        )
        with zipfile.ZipFile(BytesIO(buf)) as z:
            for e in z.infolist():
                if not e.is_dir() and Path(e.filename).parent == Path("client"):
                    (tmp / Path(e.filename).name).write_bytes(z.read(e))
    else:
        for f in (SOURCE / "client").iterdir():
            if f.is_file():
                shutil.copyfile(f, tmp / f.name)
    source = tmp / "Viewport.tsx"
    s = source.read_text()
    hook = "renderer.render(scene, camera);"
    assert s.count(hook) == 1
    source.write_text(s.replace(hook, hook + " (window as any).observed(renderer);"))
    shutil.copyfile(SOURCE / "tools/viewport_probe.tsx", tmp / "probe.tsx")
    (tmp / "index.html").write_text("""<!doctype html><html lang="zh-CN"><head>
      <meta charset="UTF-8"><title>Viewport profile</title></head>
      <body style="margin:0"><div id="root" style="position:absolute;inset:0"></div>
      <script type="module" src="/probe.tsx"></script></body></html>""")
    subprocess.run(
        [tmp / "node_modules/.bin/vite", "build", "--logLevel", "error"],
        cwd=tmp,
        check=True,
    )


def read_local(path):
    raw = path.read_bytes()
    if raw[:4] != b"glTF":
        raise ValueError("GLB required")
    n = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20 : 20 + n])
    if any("uri" in x for k in ("images", "buffers") for x in doc.get(k, [])):
        raise ValueError("external references are not allowed")
    return raw


def check(tmp, browser, args, kind, size, raw):
    context = browser.new_context(
        viewport={"width": args.width, "height": args.height}, accept_downloads=True
    )
    try:
        p = context.new_page()
        p.set_default_timeout(120000)
        errors = []
        p.on("pageerror", lambda e: errors.append(str(e)[:180]))
        p.on(
            "console",
            lambda m: errors.append(m.text[:160]) if m.type == "error" else None,
        )

        def local(route):
            origin = "http://127.0.0.1:8982/"
            url = route.request.url
            if url == origin + "private.glb" and raw:
                route.fulfill(body=raw, content_type="model/gltf-binary")
            elif url.startswith(origin):
                dest = (tmp / "dist" / (url[len(origin) :] or "index.html")).resolve()
                if dest.is_relative_to(tmp / "dist") and dest.is_file():
                    csp = "default-src 'self'; connect-src 'self' blob:; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"
                    route.fulfill(path=dest, headers={"Content-Security-Policy": csp})
                else:
                    route.abort()
            else:
                route.abort()

        p.route("**/*", local)
        p.goto("http://127.0.0.1:8982/")
        p.wait_for_function("typeof window.probe==='function'")
        window = (
            p.expect_download(timeout=150000)
            if not args.baseline and not raw
            else contextlib.nullcontext()
        )
        with window as cap:
            result = p.evaluate(
                "args=>window.probe(...args)",
                [kind, size, args.count, not args.baseline],
            )
        if cap:
            payload = cap.value.path().read_bytes()
            assert payload.startswith(b"\x89PNG")
            assert struct.unpack(">II", payload[16:24]) == (args.width, args.height)
            result["pngSize"] = [args.width, args.height]
        if not raw:
            p.screenshot(path=args.out / (kind + ".png"))
        p.mouse.move(args.width * 0.31, args.height * 0.56)
        p.evaluate("window.beginDrag()")
        p.mouse.down()
        p.mouse.move(args.width * 0.67, args.height * 0.45, steps=36)
        p.mouse.up()
        p.wait_for_timeout(500)
        result["drag"] = p.evaluate("window.endDrag()")
        assert result["drag"]["last"]["triangles"] == result["expected"]
        assert not errors, errors
        if args.metal:
            assert "Metal" in result["hw"], result["hw"]
        return result
    finally:
        context.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", help="git revision of pre-optimization client")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--private-glb",
        type=Path,
        help="Optional local self-contained GLB. No thumbnails saved.",
    )
    ap.add_argument("--count", type=int, default=24)
    ap.add_argument("--side", type=int, default=16)
    ap.add_argument("--samples", type=int, default=480)
    ap.add_argument("--width", type=int, default=800)
    ap.add_argument("--height", type=int, default=500)
    ap.add_argument("--chrome")
    gpu = ap.add_mutually_exclusive_group()
    gpu.add_argument("--swiftshader", action="store_true")
    gpu.add_argument(
        "--metal", action="store_true", help="Request the macOS ANGLE Metal backend"
    )
    args = ap.parse_args()
    if args.private_glb and args.baseline:
        ap.error("legacy client cannot decode meshopt-compressed GLBs")
    if args.count < 4 or args.side < 4 or args.samples < 320:
        ap.error("count >=4, side >=4 and samples >=320")
    args.out.mkdir(exist_ok=True, parents=True)
    raw = read_local(args.private_glb) if args.private_glb else None
    manifest = {
        "revision": args.baseline or "worktree",
        "hostLoadStart": os.getloadavg(),
        "viewport": [args.width, args.height],
        "cases": [],
    }
    modes = (
        [("private", 0)] if raw else [("assembly", args.side), ("mesh", args.samples)]
    )
    with tempfile.TemporaryDirectory() as tempname, sync_playwright() as pw:
        tmp = Path(tempname).resolve()
        build(tmp, args.baseline)
        flags = [
            "--no-proxy-server",
            "--disable-background-networking",
            "--enable-unsafe-swiftshader",
        ]
        if args.swiftshader:
            flags += ["--use-angle=swiftshader"]
        if args.metal:
            flags += ["--enable-gpu", "--use-angle=metal"]
        browser = pw.chromium.launch(executable_path=args.chrome, args=flags)
        try:
            manifest["browser"] = browser.version
            for kind, size in modes:
                print("start", kind, flush=True)
                item = check(tmp, browser, args, kind, size, raw)
                print(
                    kind, item["latencyMs"], item["stationary"], item["hw"], flush=True
                )
                manifest["cases"].append(item)
                manifest["hostLoadEnd"] = os.getloadavg()
                (args.out / "results.json").write_text(json.dumps(manifest, indent=2))
        finally:
            browser.close()


if __name__ == "__main__":
    main()
