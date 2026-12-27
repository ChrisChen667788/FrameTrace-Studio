"""Exercise the studio controls in a fresh Chrome profile, without project mutations."""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def verify(page, args):
    errors, screens, blocked = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def read_only(route):
        preview = route.request.method == "POST" and re.fullmatch(
            r"/api/advisor/[^/]+/[0-9]+/plan", urlsplit(route.request.url).path
        )
        if preview or route.request.method in ("GET", "HEAD", "OPTIONS"):
            route.continue_()
        else:
            blocked.append(route.request.method)
            route.abort()

    page.route("**/api/**", read_only)
    page.set_default_timeout(9000)
    if args.axe:
        page.add_init_script(path=str(args.axe))
    page.goto(f"http://127.0.0.1:{args.port}/")

    def by(name):
        return page.get_by_role("button", name=name, exact=True).first

    def snap(name):
        page.mouse.move(2, 2)
        page.wait_for_timeout(200)
        page.screenshot(path=args.out / f"{name}.png")
        violations = []
        if args.axe:
            violations = page.evaluate(
                """async()=> (await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}})).violations.map(v=>[v.id,v.nodes.map(n=>n.target.join(' '))])"""
            )
        screens.append({"screen": name, "violations": violations})
        print(name, violations, flush=True)

    def ready():
        page.locator(".viewport canvas").wait_for()
        page.locator(".viewportLoading").wait_for(state="hidden")
        page.locator(".prodTask").first.wait_for()

    ready()
    expect(page.locator(".pin.dimBore")).to_be_visible()
    snap("overview")
    camera = page.locator(".cameraSelect>button")
    camera.click()
    snap("camera")
    page.locator(".poses").get_by_text("侧视图").click()
    expect(page.locator(".pin.dimBore")).to_be_hidden()
    camera.click()
    by("保存机位").click()
    by("复位视角").click()
    canvas = page.locator(".canvas")
    canvas.press("d")
    expect(page.locator(".pin.dimBore")).to_be_hidden()
    canvas.press("d")
    expect(page.locator(".pin.dimBore")).to_be_visible()
    sep = page.get_by_role("separator", name="制作面板宽度")

    def width():
        return int(sep.get_attribute("aria-valuenow"))

    initial = width()
    sep.press("ArrowLeft")
    assert width() == initial + 16
    sep.press("Shift+ArrowRight")
    assert width() == initial + 14
    sep.press("Enter")
    assert width() == initial
    r = sep.bounding_box()
    x, y = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 60, y, steps=6)
    page.mouse.up()
    assert width() == initial + 60
    snap("resized")
    by("收起制作面板").click()
    expect(page.locator("#productionTools")).to_be_hidden()
    snap("focus")
    by("显示制作面板").click()
    page.locator(".toolLine .toolStar").first.click()
    by("常用收藏").click()
    expect(page.locator(".prodTask")).to_have_count(1)
    snap("starred")
    page.reload()
    ready()
    assert width() == initial + 60
    canvas.press("r")
    expect(camera).to_contain_text("已存机位")
    expect(page.locator(".pin.dimBore")).to_be_hidden()
    by("复位视角").click()
    sep.dblclick()
    assert width() == initial
    by("常用收藏").click()
    page.locator(".toolLine .toolStar").first.click()
    expect(page.locator(".noStars")).to_be_visible()
    snap("empty")
    by("制作流程").click()
    search = page.get_by_label("搜索制作工具")
    search.fill("x201")
    search.press("Alt+Enter")
    expect(page.locator(".foundCount button")).to_have_attribute("aria-pressed", "true")
    search.press("Escape")
    search.press("Escape")
    page.keyboard.press("?")
    page.locator(".keysHelp").wait_for()
    snap("shortcuts")
    page.keyboard.press("Escape")
    by("新建项目").click()
    upload = page.locator(".sourceDrop input")
    upload.set_input_files(
        {"name": "sample.exe", "mimeType": "text/plain", "buffer": b"test"}
    )
    expect(page.locator(".sourceDrop [role=alert]")).to_be_visible()
    snap("unsupported")
    by("移除导入文件").click()
    upload.set_input_files(
        {"name": "source.md", "mimeType": "text/markdown", "buffer": b"test"}
    )
    expect(page.locator(".sourceDrop b")).to_have_text("source.md")
    by("移除导入文件").click()
    page.locator(".templates").get_by_text("参数图纸").click()
    upload.set_input_files(
        {"name": "sample.svg", "mimeType": "image/svg+xml", "buffer": b"x" * 500001}
    )
    expect(page.locator(".sourceDrop [role=alert]")).to_contain_text("500 KB")
    page.keyboard.press("Escape")
    page.locator(".commandSearch").hover()
    expect(page.get_by_role("tooltip")).to_contain_text("快速前往")
    page.keyboard.press("Escape")
    expect(page.get_by_role("tooltip")).to_have_count(0)
    by("全局搜索").click()
    by("项目").click()
    expect(page.locator("#jumpOptions small").first).to_contain_text("项目")
    by("工具").click()
    jump = page.get_by_label("查找项目和功能")
    jump.fill("x201")
    expect(page.locator("#jumpOptions [role=option]")).to_have_count(1)
    snap("tools")
    jump.press("Enter")
    expect(page.locator(".wswork")).to_contain_text("DXF")
    snap("direct")
    result = {"screens": screens, "errors": errors, "blocked": blocked}
    (args.out / "checks.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2)
    )
    assert not errors and not blocked and not any(s["violations"] for s in screens), (
        result
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=8826)
    ap.add_argument("--chrome")
    ap.add_argument("--axe", type=Path)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as engine:
        browser = engine.chromium.launch(
            executable_path=args.chrome,
            args=["--no-proxy-server", "--enable-unsafe-swiftshader"],
        )
        try:
            verify(browser.new_page(viewport={"width": 1440, "height": 940}), args)
        finally:
            browser.close()
