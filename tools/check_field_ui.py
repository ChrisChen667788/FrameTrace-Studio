"""Exercise real popup windows and simulated touch in a disposable studio."""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import Error, expect, sync_playwright


def run(browser, args, engine, width, height, scale, touch):
    name = f"{engine}-{width}-{scale}"
    ctx = browser.new_context(
        viewport={"width": width, "height": height},
        device_scale_factor=scale,
        has_touch=touch,
        is_mobile=touch,
    )
    p = ctx.new_page()
    out = {
        "engine": engine,
        "width": width,
        "height": height,
        "scale": scale,
        "emulatedTouch": touch,
        "steps": [],
        "issues": [],
        "errors": [],
    }
    p.set_default_timeout(14000)

    def log(label):
        print(name, label, flush=True)
        out["steps"].append(label)

    def check(label, page=p):
        page.wait_for_timeout(175)
        # about:blank popups can replace their initial Document. Install the
        # runtime after attachment, so axe evaluates this exact document.
        if args.axe and not page.evaluate("!!window.axe"):
            page.evaluate("() => {" + args.axe.read_text() + "\n}")
        res = page.evaluate(
            """async scan=>{
            const overflow=[...document.querySelectorAll("body,header,.dockSatellite,.dockBar,.dockPicker,.dockMount > *,.bindings,dialog[open]")].filter(e=>e.clientWidth&&e.scrollWidth-e.clientWidth>2).map(e=>[e.className,e.scrollWidth-e.clientWidth])
            const errors=scan?(await axe.run(document,{runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]}})).violations.map(v=>[v.id,v.nodes.slice(0,3).map(n=>n.target)]):[]
            return {overflow,errors};
        }""",
            bool(args.axe),
        )
        if res["errors"] or res["overflow"]:
            out["issues"].append({label: res})
        page.screenshot(path=args.out / f"{name}-{label}.png")
        log(label)

    def popup(selector, close=False):
        with p.expect_popup() as event:
            p.keyboard.press("Control+Shift+8")
        child = event.value
        child.set_default_timeout(10000)
        child.locator(selector).first.wait_for()
        expect(child).to_have_title(re.compile(".+ · 镜证"))
        out.setdefault("titles", []).append(child.title())
        if close:
            child.locator(".prodFind input").fill("DXF")
            check("separate", child)
            child.close()
            expect(p.locator(".prodFind input")).to_have_value("DXF")
        else:
            check("inspector" if selector == ".inspector" else "shot", child)
            if selector == ".inspector" and engine == "chromium":
                # Do not request window placement access in any real profile.
                child.evaluate("""()=>{
                    const primary={}, secondary={availWidth:1600,availHeight:900,availLeft:-1600,availTop:0};
                    const details={currentScreen:primary,screens:[primary,secondary]};
                    Object.defineProperty(screen,"isExtended",{value:true,configurable:true});
                    window.getScreenDetails=async()=>details;
                    window.moveTo=(x,y)=>{window.requested=[x,y];details.currentScreen=secondary};
                    window.resizeTo=()=>{};
                    window.dispatchEvent(new Event("focus"))
                }""")
                next_screen = child.get_by_text("移至下一屏", exact=True)
                next_screen.click()
                child.wait_for_function(
                    "()=>window.requested && window.requested[0]<0 && window.requested[1]>=0"
                )
                child.evaluate(
                    "()=>{window.getScreenDetails=async()=>{throw Error('simulated denial')}}"
                )
                next_screen.click()
                expect(child.locator(".dockBar strong")).to_contain_text("手动拖动")
                out["simulatedScreenPlacement"] = "negative X + denied permission"
                child.locator(".dockReturn").focus()
                # The shortcut closes the OS window during keydown, before
                # the browser can dispatch keyup to that browsing context.
                try:
                    child.keyboard.press("Control+Shift+8")
                except Error:
                    if not child.is_closed():
                        raise
                assert child.is_closed() or child.wait_for_event("close", timeout=3000)
            else:
                child.locator(".dockReturn").click()
        p.locator(selector).first.wait_for()
        p.bring_to_front()
        log("returned " + selector)

    ctx.on(
        "page",
        lambda page: page.on(
            "pageerror", lambda err: out["errors"].append(str(err)[:150])
        ),
    )
    p.on("pageerror", lambda err: out["errors"].append(str(err)[:150]))
    try:
        p.goto(f"http://127.0.0.1:{args.port}")
        p.locator(".prodTask").first.wait_for(state="attached")
        out["screen"] = p.evaluate(
            "()=>[innerWidth,innerHeight,devicePixelRatio,navigator.maxTouchPoints,navigator.userAgent]"
        )
        assert abs(out["screen"][2] - scale) < 0.05
        if touch:
            p.evaluate(
                """()=>{window.testTaps=0;document.addEventListener("touchstart",()=>window.testTaps++,true)}"""
            )

            def tap(text):
                p.locator(
                    ".compactNav button:visible,aside .studio-switch button:visible"
                ).filter(has_text=text).first.tap()

            tap("工业工程")
            p.locator(".ie nav button").nth(3).tap()
            t = p.locator(".ieReadback tbody tr button").last
            t.tap()
            expect(t).to_have_attribute("aria-pressed", "true")
            check("touch-hole")
            tap("项目台")
            p.locator(".crumb").tap()
            p.locator("dialog .item").filter(has_text="逆流").first.tap()
            cut = p.locator(".prodCuts button").nth(2)
            cut.tap()
            expect(cut).to_have_attribute("aria-pressed", "true")
            expect(p.locator(".masterSeek input")).to_have_value(
                cut.get_attribute("data-frame")
            )
            check("touch-seek")
            tap("精剪")
            p.locator(".ft6-nav button").nth(3).tap()
            p.locator(".tl8-grid,.tl8-chipset").first.wait_for()
            check("touch-tracks")
            out["touchEvents"] = p.evaluate("window.testTaps")
            assert out["touchEvents"] >= 7
        else:
            key = p.keyboard.press
            launcher = p.locator(".dockLauncher")
            launcher.wait_for()
            assert "制作面板布局" in launcher.aria_snapshot()
            key("Control+Shift+7")
            current = p.locator(".dockPicker button").first
            expect(current).to_be_focused()
            check("menu")
            key("ArrowDown")
            key("Enter")
            p.wait_for_selector(".dockSlot[data-position=left] .prodRight")
            key("Control+Shift+7")
            expect(p.locator(".dockPicker button").nth(1)).to_be_focused()
            key("ArrowDown")
            key("Enter")
            grip = p.locator(".dockGrip")
            grip.wait_for()
            area = p.locator(".dockSlot[data-position=float]")
            b = area.bounding_box()
            grip.press("ArrowLeft")
            grip.press("Shift+ArrowRight")
            assert (
                area.bounding_box()["x"] == b["x"] - 16
                and area.bounding_box()["width"] == b["width"] + 16
            )
            check("float")
            # The top-layer menu must stay above the top-layer panel.
            launcher.click()
            p.locator(".dockPicker button").nth(2).click()
            corner = p.locator(".dockResize").bounding_box()
            p.mouse.move(corner["x"] + 8, corner["y"] + 8)
            p.mouse.down()
            p.mouse.move(corner["x"] - 25, corner["y"] - 25, steps=6)
            p.mouse.up()
            assert area.bounding_box()["width"] < b["width"], str(
                [corner, b, area.bounding_box()]
            )
            g = grip.bounding_box()
            p.mouse.move(g["x"] + 20, g["y"] + 15)
            p.mouse.down()
            p.mouse.move(20, 160, steps=9)
            p.mouse.up()
            p.wait_for_selector(".dockSlot[data-position=left] .prodRight")
            log("drag-resize-snap")
            key("Control+Shift+9")
            p.wait_for_selector(".dockSlot[data-position=right] .prodRight")
            launcher.focus()
            popup(".prodTask", True)
            field = p.locator(".prodFind input")
            field.press("Control+Shift+1")
            expect(field).to_have_value("DXF")
            launcher.focus()
            key("Shift+?")
            bindings = p.locator(".bindings")
            edit = bindings.locator("button").first
            edit.click()
            edit.press("Control+Shift+2")
            expect(bindings.get_by_role("status")).to_contain_text("已分配")
            edit.press("Control+Shift+0")
            bindings.get_by_text("保存键位").click()
            expect(bindings.get_by_role("status")).to_contain_text("已保存")
            check("keys")
            key("Escape")
            p.reload()
            launcher.wait_for()
            key("Control+Shift+0")
            p.wait_for_selector(".inspector")
            popup(".inspector")
            key("Control+Shift+2")
            launcher.wait_for()
            # Deliberately simulate a blocked popup, then check the fallback.
            p.evaluate("()=>{window.open=()=>null}")
            key("Control+Shift+8")
            p.locator(".dockNotice").wait_for()
            grip.wait_for()
            key("Control+Shift+9")
            log("blocked popup fallback")
            p.reload()
            p.locator(".crumb").click()
            p.locator("dialog .item").filter(has_text="逆流").first.click()
            p.locator(".prodCuts").wait_for()
            key("Control+Shift+3")
            p.locator(".ft6-inspect").wait_for()
            launcher.focus()
            popup(".ft6-inspect")
            check("film")
        out["complete"] = not (out["issues"] or out["errors"])
        if not out["complete"]:
            print(out["issues"], out["errors"], flush=True)
        return out["complete"]
    except (Error, AssertionError, OSError) as exc:
        out["failure"] = str(exc)[:400]
        print(name, out["failure"], flush=True)
        p.screenshot(path=args.out / f"{name}-failed.png")
        return False
    finally:
        (args.out / f"{name}.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2)
        )
        ctx.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", required=True, type=Path)
    cli.add_argument("--port", required=True, type=int)
    cli.add_argument("--chrome")
    cli.add_argument("--webkit")
    cli.add_argument("--axe", type=Path)
    cli.add_argument("--only")
    args = cli.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    result = []
    with sync_playwright() as pw:
        for name in ("chromium", "webkit"):
            if args.only and args.only != name:
                continue
            b = (
                pw.chromium.launch(
                    executable_path=args.chrome,
                    args=["--enable-unsafe-swiftshader", "--no-proxy-server"],
                )
                if name == "chromium"
                else pw.webkit.launch(executable_path=args.webkit)
            )
            try:
                for spec in (
                    [(1280, 800, 1.5, False), (960, 620, 2, False), (390, 844, 3, True)]
                    if name == "chromium"
                    else [(1440, 940, 2, False), (768, 1024, 2, True)]
                ):
                    result.append(run(b, args, name, *spec))
            finally:
                b.close()
    if not result or not all(result):
        raise SystemExit(1)
