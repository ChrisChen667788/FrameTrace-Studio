"""Read-only browser review against a local server with the three sample projects."""

import argparse
import json
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def review(p, args):
    results = []
    failures = []

    def err(e):
        failures.append(str(e)[:500])

    p.set_default_timeout(18000)
    p.on("pageerror", err)
    p.on("console", lambda msg: err(msg.text) if msg.type == "error" else None)
    p.on(
        "response",
        lambda r: err((r.status, r.url.split("/")[-1])) if r.status >= 400 else None,
    )
    if args.axe:
        p.add_init_script(path=str(args.axe))
    p.goto(f"http://127.0.0.1:{args.port}/")
    p.locator(".adStart:enabled").wait_for()
    p.wait_for_selector(".viewport canvas")
    p.locator(".viewportLoading").wait_for(state="hidden")

    def take(name, selector=None):
        if selector:
            p.wait_for_selector(selector)
        if name in ("movie", "sequence", "timeline"):
            p.wait_for_function("""()=>Array.from(document.querySelectorAll(".scene video"))
              .every(v=>v.readyState>=2&&!v.seeking)""")
        if name == "movie":
            p.wait_for_selector(".prodCuts .cutMini")
        p.wait_for_timeout(240)
        p.mouse.move(1, 1)
        p.screenshot(path=args.out / f"{name}-{args.width}.png")
        layout = p.evaluate("""() => {
          const boxes=['body','.shell','.scene','.workspace','.prod','.prodTitle','.prodTop','.prodRight','.prodTracks','.prodStats','.compactNav','.masterBar','header','.searchScope','.toolLine','.keysHelp','.ieBody','.ws','.wswork','.ho','.ft6-edit','.desk-body','dialog[open]'];
          const overflow=boxes.flatMap(s=>Array.from(document.querySelectorAll(s))).filter(e=>e.clientWidth && e.scrollWidth>e.clientWidth+2).map(e=>[e.className||'page',e.scrollWidth-e.clientWidth])
          const box=s=>Math.round(document.querySelector(s)?.getBoundingClientRect().width||0)
          return {overflow,viewer:box('.prodView'),window:innerWidth}
        }""")
        violations = (
            p.evaluate(
                """async()=>{const r=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}});return r.violations.map(v=>({rule:v.id,impact:v.impact,nodes:v.nodes.map(n=>({target:n.target.join(' '),why:n.failureSummary.slice(0,300)}))}))}"""
            )
            if args.axe
            else []
        )
        print(
            args.width,
            name,
            layout["overflow"],
            [v["rule"] for v in violations],
            flush=True,
        )
        results.append(dict(screen=name, **layout, violations=violations))
        (args.out / f"review-{args.width}.json").write_text(
            json.dumps(
                {"screens": results, "errors": failures, "axe": bool(args.axe)},
                ensure_ascii=False,
                indent=2,
            )
        )

    def nav(label):
        p.locator(
            "aside .studio-switch button:visible,.compactNav button:visible"
        ).filter(has_text=label).first.click()

    def dismiss():
        p.keyboard.press("Escape")
        p.locator("dialog[open]").wait_for(state="hidden")

    def button(text):
        return p.get_by_role("button", name=text, exact=True).first

    take("home")
    p.keyboard.press("Control+Shift+k")
    field = p.get_by_label("查找项目和功能")
    expect(field).to_be_focused()
    field.fill("视图")
    p.keyboard.press("ArrowDown")
    take("jump", "#jumpOptions")
    field.fill("新建项目")
    p.keyboard.press("Enter")
    take("new", ".templates")
    form = p.locator(".shellDialog")
    form.locator("textarea").fill("保留切换前的讲解原文")
    form.get_by_text("参数图纸", exact=True).click()
    form.get_by_text("资料成片", exact=True).click()
    expect(form.locator("textarea")).to_have_value("保留切换前的讲解原文")
    dismiss()
    p.keyboard.press("/")
    search = p.get_by_label("搜索制作工具")
    expect(search).to_be_focused()
    search.fill("DXF")
    search.press("ArrowDown")
    take("search", "#found-0")
    search.press("Enter")
    p.wait_for_selector(".wswork")
    p.locator(".extendedBar button").first.click()
    expect(search).to_have_value("DXF")
    search.press("Escape")
    expect(search).to_have_value("")
    search.press("Escape")
    p.locator(".adStart").click()
    take("advisor", "dialog.ftAdvisor[open]")
    dismiss()
    button("交付核验").click()
    take("acceptance", "dialog.ftReview[open]")
    dismiss()
    button("团队与渲染").click()
    take("team", "dialog.session86[open]")
    dismiss()
    nav("模型")
    p.wait_for_selector(".viewport canvas")
    p.locator(".viewportLoading").wait_for(state="hidden")
    take("editor", ".inspector")
    button("石墨金属").click()
    button("放大模型").click()
    button("缩小模型").click()
    button("网格").click()
    expect(button("网格")).to_have_attribute("aria-pressed", "false")
    button("网格").click()
    with p.expect_download() as cap:
        button("保存当前视角 PNG").click()
    assert cap.value.path().read_bytes().startswith(bytes.fromhex("89504e47"))
    if button("全屏预览").count():
        button("全屏预览").click()
        button("退出全屏").click()
        button("全屏预览").wait_for()
    p.locator(".canvas").press("ArrowLeft")
    take("graphite")
    button("复位视角").click()
    p.locator("header .primary").click()
    take("export", ".exports")
    dismiss()
    nav("工业工程")
    p.locator(".ie nav").get_by_text("孔位", exact=True).click()
    rows = p.locator(".ieReadback tbody tr")
    rows.nth(3).locator("button").click()
    take("industrial", ".ieReadback")
    rows.nth(3).locator("button").press("End")
    expect(rows.last.locator("button")).to_have_attribute("aria-pressed", "true")
    nav("专业工坊")
    take("workshop", ".wswork")
    nav("项目台")
    take("desk", ".desk-body")
    nav("复核交接")
    take("review", ".ho-heading")
    p.locator(".crumb").click()
    p.locator("dialog .item").filter(has_text="逆流").first.click()
    take("movie", ".prodCuts")
    p.locator(".prodCuts button").nth(2).click()
    expect(p.locator(".prodCuts button").nth(2)).to_have_attribute(
        "aria-pressed", "true"
    )
    master = p.locator(".masterMonitor")
    master.locator("video").wait_for()
    start = p.locator(".prodCuts button").nth(2).get_attribute("data-frame")
    expect(master.locator("input[type=range]")).to_have_value(start)
    master.locator("video").press("ArrowRight")
    expect(master.locator("input[type=range]")).to_have_value(str(int(start) + 1))
    button("成片静音").click()
    button("外挂字幕").click()
    expect(button("外挂字幕")).to_have_attribute("aria-pressed", "true")
    master.locator("select").select_option("1.5")
    assert master.locator("video").evaluate(
        "v=>v.playbackRate===1.5 && v.muted && v.textTracks[0].mode==='showing'"
    )
    button("播放成片").click()
    button("暂停成片").click()
    if button("成片全屏").count():
        button("成片全屏").click()
        button("退出成片全屏").click()
    nav("精剪")
    take("timeline", ".ft6-edit")
    p.locator(".ft6-nav button").nth(1).click()
    p.locator(".cutIndex button").nth(2).click()
    take("sequence")
    p.locator(".ft6-nav button").nth(3).click()
    take("tracks", ".tl8-grid,.tl8-chipset")
    if p.locator(".tl8-grid").count():
        button("放大").click()
        button("适配全部镜头").click()
    p.locator(".ft6-nav button").nth(2).click()
    take("delivery")
    assert not failures, failures
    assert all(not r["overflow"] for r in results)
    assert all(not r["violations"] for r in results)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8826)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=940)
    ap.add_argument("--axe", type=Path, help="Path to an optional local axe.min.js")
    ap.add_argument("--chrome", help="Path to a local Chrome executable")
    args = ap.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as engine:
        b = engine.chromium.launch(
            executable_path=args.chrome,
            args=[
                "--disable-background-networking",
                "--no-proxy-server",
                "--enable-unsafe-swiftshader",
            ],
        )
        try:
            review(
                b.new_page(viewport={"width": args.width, "height": args.height}), args
            )
        finally:
            b.close()
