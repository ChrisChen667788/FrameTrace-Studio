"""Read-only subview audit against the seeded industrial and film workspace."""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


def check(page, args):
    errors, rows, blocked = [], [], []
    page.set_default_timeout(16000)
    page.on("pageerror", lambda e: errors.append(str(e)[:300]))

    def gate(route):
        path = urlsplit(route.request.url).path
        # Both endpoints return calculations. Never allow execute, edit or render here.
        preview = route.request.method == "POST" and (
            path == "/api/industrial/analyze"
            or re.fullmatch(r"/api/advisor/[^/]+/[0-9]+/plan", path)
        )
        if not preview and route.request.method not in {"GET", "HEAD", "OPTIONS"}:
            blocked.append([route.request.method, path.split("/")[-1]])
            route.abort()
        else:
            route.continue_()

    page.route("**/api/**", gate)
    page.add_init_script(path=str(args.axe))

    def audit(name):
        page.wait_for_timeout(210)
        stats = page.evaluate("""async()=>{
        const selectors=['body','.workspace','.compactNav','.ieBody','.desk-body','.ho','.prodRight','.ft6-edit','.inspector','dialog[open]'];
        const spill=Array.from(document.querySelectorAll(selectors.join(','))).filter(e=>e.clientWidth&&e.scrollWidth-e.clientWidth>2).map(e=>e.className);
        const a=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}});
        return {spill,issues:a.violations.map(v=>[v.id,v.nodes.slice(0,4).map(n=>n.target[0])])}
        }""")
        rows.append({"name": name, **stats})
        print(name, stats, flush=True)
        if stats["spill"] or stats["issues"]:
            page.screenshot(path=args.out / f"issue-{args.width}-{len(rows)}.png")
        (args.out / f"routes-{args.width}.json").write_text(
            json.dumps(
                {"routes": rows, "errors": errors, "blocked": blocked},
                ensure_ascii=False,
                indent=2,
            )
        )

    def nav(label):
        page.locator(
            "aside .studio-switch button:visible,.compactNav button:visible"
        ).filter(has_text=label).first.click()

    def cycle(section, sel):
        tabs = page.locator(sel + " button[aria-pressed]")
        tabs.first.wait_for()
        for i in range(tabs.count()):
            tab = tabs.nth(i)
            tab.click()
            expect(tab).to_have_attribute("aria-pressed", "true")
            audit(section + " / " + tab.inner_text().strip())

    def dialog(open_button, section, selector):
        open_button.click()
        cycle(section, selector)
        page.keyboard.press("Escape")
        page.locator("dialog[open]").wait_for(state="hidden")

    page.goto(f"http://127.0.0.1:{args.port}")
    page.locator(".adStart:enabled").wait_for()
    for name in ["引导", "审阅", "工作室"]:
        page.locator(".modes button").filter(has_text=name).click()
        page.locator(".prodTask").first.wait_for()
        audit("制作中心 / " + name)
    dialog(page.locator(".adStart"), "经验助手", ".ftAdvisor nav")
    dialog(page.get_by_role("button", name="交付核验", exact=True), "核验", ".frTabs")
    nav("模型")
    cycle("模型", ".workspace .tabs[aria-label=项目视图]")
    nav("工业工程")
    cycle("工程", ".ie nav")
    nav("项目台")
    cycle("项目台", ".desk6 nav")
    nav("复核交接")
    cycle("工业交接", ".ho-tabs")
    page.locator(".crumb").click()
    page.locator("dialog .item").filter(has_text="逆流").first.click()
    page.locator(".prodCuts").wait_for()
    nav("视频")
    cycle("视频", ".workspace .tabs[aria-label=项目视图]")
    nav("精剪")
    cycle("精剪", ".ft6-nav")
    nav("复核交接")
    cycle("视频交接", ".ho-tabs")
    assert not errors and not blocked, (errors, blocked)
    assert all(not r["spill"] and not r["issues"] for r in rows)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--port", type=int, default=8826)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=940)
    ap.add_argument("--chrome")
    ap.add_argument("--axe", type=Path, required=True)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as engine:
        b = engine.chromium.launch(
            executable_path=args.chrome,
            args=["--no-proxy-server", "--enable-unsafe-swiftshader"],
        )
        try:
            check(
                b.new_page(viewport={"width": args.width, "height": args.height}), args
            )
        finally:
            b.close()
