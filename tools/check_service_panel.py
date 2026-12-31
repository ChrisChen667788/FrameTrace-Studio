"""Exercise local catalog and redacted transfer preview in a disposable workspace.

Run with Python 3.12, Playwright, installed browser engines and the built client.
Pass --python for a separate Python with the application dependencies.
"""

import argparse
import base64
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from subprocess import Popen, run
from time import sleep
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SETUP = """
from frametrace.pipeline_registry import Registry
from pathlib import Path
import sys
def example(i):
    return dict(id=f'studio_voice_{i}', label='工作室配音', model='Voice-A',
                zone='machine' if i==0 else 'lan', protocol='http' if i==0 else 'job',
                version=f'1.{i}', steps=['voice'],auth_ref='broker.voice',
                address='http://127.0.0.1:9070/Voice' if i==0 else 'https://10.0.0.8/Voice')
Registry(Path(sys.argv[1])).install([example(0),example(1)],revision=0)
"""


def exercise(browser, engine, width, args):
    folder = args.out / f"{engine}-{width}"
    folder.mkdir(parents=True, exist_ok=True)
    context = browser.new_context(
        viewport={"width": width, "height": 940 if width >= 1200 else 844},
        has_touch=width < 600,
        reduced_motion="reduce",
        accept_downloads=True,
    )
    page = context.new_page()
    errors, captures, writes, library_ops = [], [], [], []
    base = f"http://127.0.0.1:{args.port}/"
    page.set_default_timeout(7000)
    if args.axe:
        page.add_init_script(path=args.axe)
    page.on("pageerror", lambda error: errors.append(str(error)))

    def restrict(route):
        request = route.request
        # WebKit routes browser-local object URLs through Playwright as image GETs.
        if (
            request.url.startswith("blob:" + base)
            and request.method == "GET"
            and request.resource_type == "image"
        ):
            route.continue_()
            return
        if (
            request.method == "POST"
            and request.url.startswith(base + "api/director/")
            and "/photos/" in request.url
        ):
            operation = request.url.rsplit("/", 1)[-1]
            if operation in ("import", "lookup", "preview", "original"):
                library_ops.append(operation)
                route.continue_()
                return
        if request.method != "GET":
            writes.append(request.url.rsplit("/", 1)[-1])
        if not request.url.startswith(base) or (
            request.method != "GET"
            and not request.url.endswith(("/transfer", "/preview", "/evidence"))
        ):
            errors.append(
                f"unexpected {request.method} {request.resource_type} {request.url.split(chr(58))[0]} request"
            )
            route.abort()
        else:
            route.continue_()

    def capture(label):
        page.screenshot(path=folder / (label + ".png"))
        overflow = page.locator(
            ".ftScroll, .svPanel, .svCompare, .svRow, .svFilters, .svPath, .draftBackup, .ftEvidence, .evGrid, .evLine, .ftLibrary, .ftReplacePhoto"
        ).evaluate_all(
            "(rows)=>rows.filter(x=>x.scrollWidth>x.clientWidth+2).map(x=>[x.className,x.scrollWidth-x.clientWidth])"
        )
        violations = (
            page.evaluate("""async()=> (await axe.run(document,{runOnly:{type:'tag',
            values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}}))
            .violations.map(v=>[v.id, v.nodes.slice(0,3).map(n=>[n.target,n.failureSummary])])""")
            if args.axe
            else []
        )
        captures.append(
            {"label": label, "overflow": overflow, "violations": violations}
        )
        print(engine, width, label, overflow, violations, flush=True)

    page.route("**/*", restrict)
    page.goto(base)

    def button(label):
        return page.get_by_role("button", name=label, exact=True).first

    if width <= 1080:
        button("项目导航").click()
    button("制作管线").click()
    task = page.get_by_label("制作要求", exact=True)
    task.fill("工况 A")
    button("三家同题").click()
    prompt = page.get_by_role("textbox", name="场景要求", exact=True)
    prompt.fill("保留基准孔")
    page.keyboard.press("Escape")
    if width <= 1080:
        button("项目导航").click()
    button("制作管线").click()
    expect(task).to_have_value("工况 A")
    page.locator(".draftBackup summary").click()
    with page.expect_download() as event:
        button("保存草稿文件").click()
    artifact = folder / "synthetic.json"
    event.value.save_as(artifact)
    payload = json.loads(artifact.read_text())
    assert payload["data"]["scene"]["prompt"] == "保留基准孔"
    # The old tab is closed, so neither backup nor restore can depend on sessionStorage.
    page.close()
    page = context.new_page()
    if args.axe:
        page.add_init_script(path=args.axe)
    page.route("**/*", restrict)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(9000)
    page.goto(base)
    if width <= 1080:
        button("项目导航").click()
    button("制作管线").click()
    task = page.get_by_label("制作要求", exact=True)
    expect(task).to_have_value("")
    task.fill("工况 B")
    page.locator(".draftBackup summary").click()
    draft = page.locator(".draftSource")
    draft.set_input_files(
        {
            "name": "wrong.json",
            "mimeType": "application/json",
            "buffer": json.dumps({**payload, "v": 999}).encode(),
        }
    )
    expect(page.locator(".draftBackup [role=alert]")).to_contain_text("其他项目或修订")
    expect(task).to_have_value("工况 B")
    draft.set_input_files(artifact)
    button("确认恢复").scroll_into_view_if_needed()
    capture("draft")
    button("确认恢复").click()
    expect(task).to_have_value("工况 A")
    button("撤销恢复").click()
    expect(task).to_have_value("工况 B")
    draft.set_input_files(artifact)
    button("确认恢复").click()
    button("三家同题").click()
    expect(page.get_by_role("textbox", name="场景要求", exact=True)).to_have_value(
        "保留基准孔"
    )
    prompt = page.get_by_role("textbox", name="场景要求", exact=True)
    library = page.locator(".ftLibrary")
    library.locator("summary").click()
    expect(library.locator("summary")).to_contain_text("原件")
    expect(library.get_by_label("导入原件")).to_be_enabled()
    use = library.get_by_role("button", name="用作参考图")
    # A unique name per context keeps this fixture independent of other engines.
    for idx in (1, 2):
        png = page.evaluate(
            """i => {
          const el=document.createElement("canvas");el.width=240+i;el.height=160;
          const c=el.getContext("2d");c.fillStyle="#192127";c.fillRect(0,0,260,160)
          c.fillStyle="#87eacf";c.fillRect(30,32,88+i*18,96)
          return el.toDataURL().split(",")[1]
        }""",
            idx,
        )
        name = f"base-{engine}-{width}-{idx}.png"
        library.get_by_label("导入原件").set_input_files(
            {"name": name, "mimeType": "image/png", "buffer": base64.b64decode(png)}
        )
        expect(library.locator(".photoList")).to_contain_text(name[:-4])
        expect(use).to_be_enabled()
        use.click()
        if idx == 1:
            first = name
            expect(page.locator(".ftFileName").first).to_contain_text(name)
            lock = page.get_by_label("锁定区域", exact=False).first
            lock.fill("0,0,36,36")
        else:
            keep = button("保留原设置")
            expect(keep).to_be_focused()
            expect(page.locator(".ftReplacePhoto")).to_contain_text("锁定区域")
            capture("replace")
            keep.click()
            expect(lock).to_have_value("0,0,36,36")
            expect(page.locator(".ftFileName").first).to_contain_text(first)
            use.click()
            button("确认更换参考图").click()
            expect(lock).to_have_value("")
            expect(page.locator(".ftFileName").first).to_contain_text(name)
            expect(prompt).to_have_value("保留基准孔")
    assert library_ops.count("import") == 2 and library_ops.count("original") == 3
    button("委托与分镜").click()
    panel = page.locator(".ftEvidence")
    panel.locator("summary").click()
    button("检查同型误用示例").click()
    expect(panel.locator(".evReport")).to_contain_text("同型图片只可说明原理")
    panel.locator(".evReport").evaluate("(e)=>e.scrollIntoView({block:'center'})")
    capture("sources")
    panel.get_by_label("目标设备号", exact=True).fill("B1")
    expect(panel.locator(".evReport")).to_be_empty()
    for name, val in [
        ("目标修订", "R2"),
        ("待核对的讲稿", "设备已安装"),
        ("来源编号", "SRC1"),
        ("资料设备号", "B1"),
        ("资料修订", "R2"),
        ("原件页码", "1"),
        ("原件行号", "2"),
    ]:
        panel.get_by_label(name, exact=True).fill(val)
    panel.get_by_role("combobox", name="资料类型", exact=True).select_option(
        "acceptance"
    )
    original = b"non-sensitive test fixture"
    panel.get_by_label("选择原件计算摘要").set_input_files(
        {"name": "fixture.txt", "mimeType": "text/plain", "buffer": original}
    )
    expect(panel.get_by_label("原件 SHA-256")).to_have_value(
        hashlib.sha256(original).hexdigest()
    )
    button("核对这句话").click()
    expect(panel.locator(".evReport")).to_contain_text("本项目未取得")
    expect(button("复查并下载复核稿")).to_have_count(0)
    capture("rights")
    panel.locator("summary").click()
    button("管线设置").click()
    button("服务目录").focus()
    page.keyboard.press("Enter")
    expect(button("返回工序")).to_be_focused()
    box = page.get_by_label("搜索服务目录")
    box.fill("工作室")
    rows = page.locator(".svRow")
    expect(rows).to_have_count(2)
    rows.first.click()
    rows.last.click()
    expect(page.locator(".svCompare")).to_contain_text("audio/wav")
    expect(page.locator(".svCompare")).to_be_focused()
    expect(page.locator(".svCompare")).to_contain_text("job")
    expect(page.locator(".svCompare")).to_contain_text("http")
    page.locator(".ftScroll").evaluate("(el)=>el.scrollTop=0")
    capture("compare")
    button("清空对比").click()
    box.fill("不存在的服务")
    button("清除筛选").click()
    button("下一页服务").click()
    expect(rows).to_have_count(3)
    button("变更记录").click()
    page.locator(".svChange summary").first.click()
    expect(page.locator(".svChange")).to_contain_text("studio_voice_1")
    capture("history")
    button("返回工序").click()
    expect(button("服务目录")).to_be_focused()
    button("外发预检").click()
    file = page.locator(".svInputs input[type=file]")
    file.set_input_files(
        {
            "name": "private.json",
            "mimeType": "application/json",
            "buffer": b'{"a":{"api_key":"synthetic"}}',
        }
    )
    button("开始预检").click()
    expect(page.locator(".svPanel [role=alert]")).to_be_visible()
    expect(button("导出脱敏诊断")).to_have_count(0)
    capture("reject")
    file.set_input_files(
        {
            "name": "marker.json",
            "mimeType": "application/json",
            "buffer": b'{"note":"synthetic"}',
        }
    )
    page.get_by_label("附加限制").fill("禁止联网")
    button("开始预检").click()
    expect(button("导出脱敏诊断")).to_be_visible()
    with page.expect_download() as completed:
        button("导出脱敏诊断").click()
    data = completed.value.path().read_text()
    body = json.loads(data)
    assert not any(
        x in data
        for x in ["marker", "synthetic", "studio_voice", "broker.voice", "127.0.0.1"]
    )
    assert (
        body["sent"] is False and len(body["steps"]) == 16 and body["file_count"] == 1
    )
    expect(page.locator(".svPath")).to_have_count(16)
    expect(page.locator(".svRuleSummary")).to_contain_text("禁止联网")
    capture("transfer")
    page.get_by_label("附加限制").fill("禁止外发")
    expect(button("导出脱敏诊断")).to_have_count(0)
    button("返回工序").click()
    expect(button("外发预检")).to_be_focused()
    page.get_by_label("部署模式").select_option("hybrid")
    button("外发预检").click()
    expect(button("开始预检")).to_have_count(0)
    button("返回工序").click()
    button("放弃预演").click()
    expect(page.get_by_label("部署模式")).to_have_value("desktop")
    context.close()
    report = {
        "browser": browser.version,
        "width": width,
        "captured": captures,
        "errors": errors,
        "writes": writes,
        "photo_operations": library_ops,
        "axe": bool(args.axe),
    }
    (folder / "results.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2)
    )
    assert not errors and writes == [
        "evidence",
        "evidence",
        "transfer",
        "transfer",
        "preview",
    ], report
    assert not any(x["overflow"] or x["violations"] for x in captures), report


def main():
    import os
    import socket

    parser = argparse.ArgumentParser()
    parser.add_argument("--python", default=sys.executable)
    parser.add_argument("--axe", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--engines",
        nargs="+",
        choices=["chromium", "webkit", "firefox"],
        default=["chromium"],
    )
    parser.add_argument("--widths", nargs="+", type=int, default=[1440, 390, 320])
    parser.add_argument(
        "--webkit", type=Path, help="Existing Playwright WebKit launcher"
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        args.port = sock.getsockname()[1]
        sock.close()
        run([args.python, "-c", SETUP, work], cwd=ROOT, check=True)
        server = Popen(
            [
                args.python,
                "-m",
                "uvicorn",
                "frametrace.app:app",
                "--host",
                "127.0.0.1",
                "--log-level",
                "warning",
                "--port",
                str(args.port),
            ],
            cwd=ROOT,
            env={**os.environ, "FT_HOME": work, "FT_DEMO_BUILDS": "manual"},
        )
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError("Local service could not start")
                try:
                    with urlopen(f"http://127.0.0.1:{args.port}/", timeout=2):
                        break
                except OSError:
                    sleep(0.15)
            else:
                raise RuntimeError("Local service timeout")
            with sync_playwright() as pw:
                for engine in args.engines:
                    browser = getattr(pw, engine).launch(
                        executable_path=args.webkit if engine == "webkit" else None
                    )
                    try:
                        for width in args.widths:
                            exercise(browser, engine, width, args)
                    finally:
                        browser.close()
        finally:
            server.terminate()
            server.wait(timeout=20)


if __name__ == "__main__":
    main()
