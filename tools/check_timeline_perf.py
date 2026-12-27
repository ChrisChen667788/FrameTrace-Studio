"""Real four-track stress test using synthetic training text in a disposable workspace.

Use a Playwright Python interpreter to run this script. Only the local server
subprocess uses the project Python environment. Both UI builds must be trusted.
"""

import argparse
import hashlib
import json
import math
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PID = "a" * 32


def serve(root, ui, heat):
    import socket
    import sqlite3

    import uvicorn

    sys.path.insert(0, str(ROOT))
    import frametrace.app as server
    from frametrace.projects import sample

    # A draft record suppresses creation/rendering of unrelated starter films.
    with sqlite3.connect(root / "workspace.sqlite") as db:
        db.execute(
            "CREATE TABLE revision(pid TEXT, v INTEGER, body TEXT, reason TEXT, saved TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(pid,v))"
        )
        db.execute(
            "INSERT INTO revision(pid,v,body,reason) VALUES (?,1,?,?)",
            (PID, sample("heat").model_dump_json(), "压力测试草稿"),
        )
        if heat:
            report = (heat / "quality.json").read_text()
            assert json.loads(report)["fps"] == 24
            assert (
                json.loads((heat / "project.json").read_text())["title"]
                == sample("heat").title
            )
            db.execute(
                "CREATE TABLE build(pid TEXT, v INTEGER, status TEXT, error TEXT, report TEXT, PRIMARY KEY(pid,v))"
            )
            db.execute(
                "INSERT INTO build(pid,v,status,report) VALUES (?,1,'ready',?)",
                (PID, report),
            )
            dest = root / PID / "1"
            dest.mkdir(parents=True)
            for name in (
                "movie.mp4",
                "poster.jpg",
                "captions.vtt",
                "chapters.vtt",
                "quality.json",
            ):
                if (heat / name).exists():
                    shutil.copyfile(heat / name, dest / name)
    server.UI = ui
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        (root / "port").write_text(str(sock.getsockname()[1]))
        svc = uvicorn.Server(
            uvicorn.Config(server.create_app(root), log_level="warning")
        )
        svc.run(sockets=[sock])


@contextmanager
def isolated(args, ui, heat=None):
    assert (ui / "index.html").is_file()
    with tempfile.TemporaryDirectory(prefix="ft-edl-") as tmp:
        root = Path(tmp)
        proc = subprocess.Popen(
            [args.python, Path(__file__).resolve(), "--serve", root, "--ui", ui]
            + (["--heat", heat] if heat else []),
            cwd=ROOT,
        )
        try:
            for _ in range(450):
                if proc.poll() is not None:
                    raise RuntimeError("local server failed")
                try:
                    port = (root / "port").read_text()
                    url = f"http://127.0.0.1:{port}"
                    with urllib.request.build_opener(
                        urllib.request.ProxyHandler({})
                    ).open(url + "/api/projects", timeout=1) as response:
                        if json.load(response)[0]["pid"] == PID:
                            break
                except OSError:
                    time.sleep(0.16)
            else:
                raise RuntimeError("server did not become ready")
            yield url
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()


def stat(seq):
    return {
        "n": len(seq),
        "p50": round(statistics.median(seq), 2),
        "p95": round(sorted(seq)[math.ceil(len(seq) * 0.95) - 1], 2),
        "max": round(max(seq), 2),
    }


def run(args, browser, ui, modern, trial):
    from playwright.sync_api import expect

    title = "after" if modern else "before"
    record = {
        "trial": trial,
        "version": title,
        "index_sha256": hashlib.sha256((ui / "index.html").read_bytes()).hexdigest(),
    }
    errors = []
    with isolated(args, ui) as url:
        ctx = browser.new_context(viewport={"width": 1440, "height": 940})
        try:
            base = f"{url}/api/studio/{PID}/1/"

            def post(path, data):
                r = ctx.request.post(
                    base + path, data=data, headers={"x-frametrace": "local"}
                )
                assert r.ok, (r.status, r.text()[:300])
                return r.json()

            def get(path):
                r = ctx.request.get(base + path)
                assert r.ok, r.status
                return r.json()

            text = "\n".join(
                f"第 {i} 页，设备转动示意，先确认驱动部件与采样间隔，同时核对零件及安装图，最后按设备标识逐项查验。"
                for i in range(1, 241)
            )
            start = time.monotonic()
            job = post(
                "run/n045",
                {
                    "brief": text,
                    "audience": "工程师",
                    "goal": "验证长序列定位、跨镜切换与草剪持久化",
                },
            )
            doc = get("runs/" + job["rid"])["result"]["data"]["document"]
            record.update(
                cuts=len(doc["cuts"]),
                frames=doc["frames"],
                fps=doc["fps"],
                build_read_ms=round((time.monotonic() - start) * 1000, 1),
            )
            assert len(doc["cuts"]) == 240 and doc["independent"]
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)[:200]))
            page.set_default_timeout(20000)

            def open_timeline():
                page.goto(url)
                page.locator(
                    "aside .studio-switch button:visible,.compactNav button:visible"
                ).filter(has_text="精剪").first.click()
                page.locator(".ft6-nav button").nth(3).click()
                page.locator(".tl8-grid").wait_for()
                time.sleep(0.35)

            open_timeline()
            root = page.locator(".tl8[aria-label=四轨时间线]")
            root.focus()
            for zoom in [1, 64]:
                if zoom > 1:
                    for _ in range(6):
                        root.press("=")
                    expect(root.locator(".tl8-fit")).to_have_text("64×")
                    time.sleep(0.2)
                for mode in ["step", "jump"]:
                    vals = page.evaluate(
                        """async ({n,mode})=>{
                        const root=document.querySelector('.tl8[aria-label="四轨时间线"]');
                        const input=root.querySelector('.tl8-scrub input');
                        const raf=()=>new Promise(resolve=>requestAnimationFrame(resolve));
                        const put=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
                        const samples=[],delays=[];
                        const max=+input.max;
                        let peak=0;
                        for(let i=-6;i<n;i++){
                           const frame=mode==='step'?i+13:Math.floor(max*(((i+10)*97)%239)/239);
                           await raf();
                           const start=performance.now();
                           put.call(input,frame);
                           input.dispatchEvent(new Event('input',{bubbles:true}));
                           for(let j=0;j<30&&root.querySelector('.tl8-scrub small').textContent!=='F '+frame;j++) await new Promise(r=>setTimeout(r,0));
                           if(root.querySelector('.tl8-scrub small').textContent!=='F '+frame)throw Error('playhead mismatch');
                           const committed=performance.now();
                           await raf();
                           if(i>=0){
                             samples.push(performance.now()-start);
                             delays.push(committed-start);
                             peak=Math.max(peak,root.querySelectorAll('.tl8-strip *').length)
                           }
                        }
                        return {samples,delays,peak};
                    }""",
                        {"n": args.samples, "mode": mode},
                    )
                    record[f"{mode}_{zoom}x"] = {
                        "commit_ms": stat(vals["delays"]),
                        "next_raf_ms": stat(vals["samples"]),
                        "peak_strip_nodes": vals["peak"],
                    }
                    print(
                        title, trial, mode, zoom, record[f"{mode}_{zoom}x"], flush=True
                    )
            if modern:
                verify_controls(page, root, doc, get, args)
                record["saved_verified"] = True
            assert not errors, errors
        finally:
            ctx.close()
    return record


def verify_controls(page, root, doc, get, args):
    from playwright.sync_api import expect

    slider = root.locator(".tl8-scrub input")

    def f():
        return int(slider.input_value())

    def key(seq):
        root.press(seq)

    def at(n):
        expect(slider).to_have_value(str(n))

    key("End")
    at(doc["frames"] - 1)
    expect(
        root.locator(".tl8-lane").first.locator("[aria-pressed=true]")
    ).to_contain_text("C240")
    root.locator(".tl8-lane button[data-active=true]").focus()
    page.keyboard.press("Home")
    at(0)
    page.keyboard.press("ArrowRight")
    at(1)
    key("Home")
    key("l")
    page.wait_for_function("()=>+document.querySelector('.tl8-scrub input').value>5")
    key("l")
    expect(root.locator(".tl8-shuttle [role=status]")).to_contain_text("2×")
    key("k")
    start = f()
    page.wait_for_timeout(180)
    at(start)
    key("j")
    page.wait_for_function(
        "prev=>+document.querySelector('.tl8-scrub input').value<prev", arg=start
    )
    key("k")
    key("Home")
    key("ArrowRight")
    key("i")
    for _ in range(5):
        key("ArrowRight")
    key("o")
    expect(root.locator(".tl8-rangeInfo")).to_contain_text("6 帧")
    key("Shift+i")
    at(1)
    key("Shift+o")
    at(6)
    key("Shift+Space")
    expect(root.locator(".tl8-shuttle [role=status]")).to_contain_text("循环")
    page.wait_for_timeout(510)
    key("k")
    assert 1 <= f() <= 6
    key("Alt+x")
    expect(root.locator(".tl8-range")).to_have_count(0)
    key("0")
    key("Home")
    key("Shift+ArrowRight")
    at(doc["cuts"][1]["start"])
    key("ArrowRight")
    key("i")
    for _ in range(5):
        key("ArrowRight")
    key("o")
    key("z")
    expect(root.locator(".tl8-fit")).to_have_text("64×")
    key("0")
    key("=")
    key("=")
    key("=")
    root.scroll_into_view_if_needed()
    page.screenshot(path=args.out / "timeline-240.png")
    root.get_by_role("button", name="按选区修剪本镜").click()
    expected = doc["frames"] - doc["cuts"][1]["frames"] + 6
    expect(slider).to_have_attribute("max", str(expected - 1))
    key("Control+z")
    expect(slider).to_have_attribute("max", str(doc["frames"] - 1))
    key("Control+Shift+z")
    expect(slider).to_have_attribute("max", str(expected - 1))
    with page.expect_response("**/run/n046") as result:
        key("Control+s")
    assert result.value.ok, result.value.text()[:180]
    saved = get("runs/" + result.value.json()["rid"])["result"]["data"]["document"]
    assert saved["frames"] == expected and saved["cuts"][1]["frames"] == 6
    assert saved["cuts"][1]["offset"] == 1 and len(saved["cuts"]) == 240
    expect(root.locator(".tl8-feedback")).to_contain_text("已写入")
    page.reload()
    page.locator(
        "aside .studio-switch button:visible,.compactNav button:visible"
    ).filter(has_text="精剪").first.click()
    page.locator(".ft6-nav button").nth(3).click()
    expect(slider).to_have_attribute("max", str(expected - 1))
    key("End")
    at(expected - 1)
    page.set_viewport_size({"width": 320, "height": 720})
    page.wait_for_timeout(200)
    assert root.evaluate("r=>r.scrollWidth<=r.clientWidth+1")
    key("Home")
    key("i")
    key("ArrowRight")
    key("o")
    assert root.evaluate("r=>r.scrollWidth<=r.clientWidth+1")
    root.locator(".tl8-shuttle").scroll_into_view_if_needed()
    page.screenshot(path=args.out / "timeline-320.png")
    key("z")
    expect(root.locator(".tl8-fit")).to_have_text("64×")
    assert root.evaluate("r=>r.scrollWidth<=r.clientWidth+1")
    key("End")
    expect(root.get_by_role("button", name="按选区修剪本镜")).to_have_count(0)
    key("z")
    at(0)
    key("Alt+x")
    key("l")
    page.wait_for_function("()=>+document.querySelector('.tl8-scrub input').value>4")
    page.locator(".ft6-nav button").first.focus()
    expect(root.locator(".tl8-shuttle [role=status]")).to_contain_text("巡帧")
    page.wait_for_timeout(60)
    paused = f()
    page.wait_for_timeout(160)
    at(paused)


def verify_movie(args, browser):
    """Reopen a local sample film in a fresh database and check seek coalescing."""
    from playwright.sync_api import expect

    with isolated(args, args.ui.resolve(), args.heat.resolve()) as url:
        ctx = browser.new_context(viewport={"width": 1440, "height": 940})
        try:
            base = f"{url}/api/studio/{PID}/1/"
            response = ctx.request.post(
                base + "run/n045", data={}, headers={"x-frametrace": "local"}
            )
            assert response.ok, response.text()[:200]
            report = ctx.request.get(base + "runs/" + response.json()["rid"]).json()[
                "result"
            ]["data"]["document"]
            assert not report["independent"] and len(report["cuts"]) == 4
            errors = []
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)[:200]))
            page.set_default_timeout(13000)
            page.goto(url)
            page.locator(
                "aside .studio-switch button:visible,.compactNav button:visible"
            ).filter(has_text="精剪").first.click()
            page.locator(".ft6-nav button").nth(3).click()
            root = page.locator(".tl8[aria-label=四轨时间线]")
            expect(root.locator(".tl8-detail video")).to_have_count(1)
            root.locator(".tl8-heads button").nth(1).click()
            expect(root.locator("video")).to_have_count(2)

            def check():
                page.wait_for_function("""()=>{
                    const v=[...document.querySelectorAll(".tl8 video")];
                    const target=+document.querySelector(".tl8-scrub input").value;
                    return v.length===2&&v.every(x=>x.readyState>=2&&!x.seeking&&x.paused&&Math.floor(x.currentTime*24)===target);
                }""")
                return int(root.locator(".tl8-scrub input").input_value())

            assert check() == 0
            hits = []
            for n in range(7):
                target = page.evaluate(
                    """n=>{
                   const input=document.querySelector('.tl8-scrub input');
                   const put=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set;
                   let frame=0;
                   for(let i=0;i<20;i++){
                     frame=((i+11*n)*337)%(+input.max+1);
                     put.call(input,frame);
                     input.dispatchEvent(new Event('input',{bubbles:true}));
                   }
                   return frame;
                }""",
                    n,
                )
                assert check() == target
                hits.append(target)
            root.press("End")
            assert check() == report["frames"] - 1
            root.press("j")
            page.wait_for_timeout(660)
            root.press("k")
            assert check() < report["frames"] - 1
            assert not errors, errors
            return {
                "frames": report["frames"],
                "fps": report["fps"],
                "shots": len(report["cuts"]),
                "burst_size": 20,
                "settled_frames_dual_video": hits,
                "end_and_reverse": True,
                "movie_sha256": hashlib.sha256(
                    (args.heat / "movie.mp4").read_bytes()
                ).hexdigest(),
            }
        finally:
            ctx.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path)
    ap.add_argument("--python", type=Path, default=ROOT / ".venv/bin/python")
    ap.add_argument("--serve", type=Path, help=argparse.SUPPRESS)
    ap.add_argument("--ui", type=Path)
    ap.add_argument("--baseline", type=Path)
    ap.add_argument(
        "--heat",
        type=Path,
        help="Optional directory with a rendered sample('heat') film",
    )
    ap.add_argument("--media-only", action="store_true")
    ap.add_argument("--chrome")
    ap.add_argument("--samples", type=int, default=36)
    ap.add_argument("--rounds", type=int, default=2)
    args = ap.parse_args()
    if args.serve:
        serve(args.serve, args.ui, args.heat)
        return
    from playwright.sync_api import sync_playwright

    assert (
        args.out and (args.ui or args.baseline) and args.samples > 0 and args.rounds > 0
    )
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as engine:
        b = engine.chromium.launch(
            executable_path=args.chrome,
            args=["--no-proxy-server", "--disable-background-networking"],
        )
        try:
            result = {
                "platform": platform.system() + " " + platform.machine(),
                "browser": b.version,
                "trials": [],
            }
            if args.media_only and not args.heat:
                ap.error("--media-only requires --heat")
            if args.heat:
                if not args.ui:
                    ap.error("--heat requires --ui")
                result["sample"] = verify_movie(args, b)
                (args.out / "timeline.json").write_text(
                    json.dumps(result, indent=2, ensure_ascii=False)
                )
            for i in range(0 if args.media_only else args.rounds):
                pair = [(args.baseline, False), (args.ui, True)]
                for path, modern in pair if i % 2 == 0 else reversed(pair):
                    if path:
                        result["trials"].append(
                            run(args, b, path.resolve(), modern, i + 1)
                        )
                        (args.out / "timeline.json").write_text(
                            json.dumps(result, indent=2, ensure_ascii=False)
                        )
        finally:
            b.close()


if __name__ == "__main__":
    main()
