"""Integration checks for local studio controls, against a sample workspace.

Only read operations reach the server. Multipart requests and two example
review comments are intercepted inside this disposable browser context.
"""

import argparse
import json
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def exercise(browser, args):
    ctx = browser.new_context(
        viewport={"width": args.width, "height": args.height},
        has_touch=args.touch,
        reduced_motion="reduce",
        accept_downloads=True,
    )
    p = ctx.new_page()
    p.set_default_timeout(14000)
    out = args.out / str(args.width)
    out.mkdir(exist_ok=True, parents=True)
    errors = []
    captures = []
    samples = []
    p.on("pageerror", lambda exc: errors.append(str(exc)))
    if args.axe:
        p.add_init_script(path=str(args.axe))

    def routes(route):
        req = route.request
        if req.url.endswith("/api/new") and req.method == "POST":
            samples.append(req.post_data_buffer)
            route.fulfill(status=422, json={"detail": "已截获测试请求，未写入工作区"})
        elif req.method == "POST" and (
            req.url.endswith("/api/industrial/analyze")
            or re.search(r"/api/advisor/[^/]+/\d+/plan$", req.url)
        ):
            # Read-only calculations, despite using POST for the input body.
            route.continue_()
        elif req.method not in ("GET", "HEAD"):
            errors.append("unexpected write in read-only test")
            route.abort()
        elif re.search(r"/api/handoff/[^/]+/\d+$", req.url):
            response = route.fetch()
            data = response.json()
            data["issues"] = [
                {
                    "id": i,
                    "at": "2026-01-01 10:00:00",
                    "level": "normal",
                    "target": "thickness",
                    "value": 16,
                    "text": text,
                    "latest": 0,
                    "changes": [],
                    "closed": i == 2,
                }
                for i, text in [(1, "核对装配间隙的设计依据"), (2, "更新原图引用编号")]
            ]
            route.fulfill(response=response, json=data)
        else:
            route.continue_()

    ctx.route("**/api/**", routes)

    def button(label):
        return p.get_by_role("button", name=label, exact=True).first

    def nav(label):
        p.locator(
            "aside .studio-switch button:visible,.compactNav button:visible"
        ).filter(has_text=label).first.click()

    def dismiss():
        p.keyboard.press("Escape")
        p.locator("dialog[open]").wait_for(state="hidden")

    def capture(name):
        p.mouse.move(0, 0)
        p.wait_for_timeout(170)
        p.screenshot(path=out / (name + ".png"))
        result = p.evaluate(
            """async scan=>{
          const nodes="body,header,.shell,.axisPad,.prefRow,.iePair,.desk-look,.hoSearch,.exports,.shellDialog[open],.quick,.sourcePick";
          const overflow=Array.from(document.querySelectorAll(nodes)).filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+2).map(e=>[e.className,e.scrollWidth-e.clientWidth]);
          const violations=scan?(await axe.run(document,{runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]}})).violations.map(v=>[v.id,v.nodes.slice(0,5).map(n=>[n.target,n.failureSummary])]):[];
          return {overflow,violations}
        }""",
            bool(args.axe),
        )
        captures.append({"view": name, **result})
        print(
            args.width,
            name,
            result["overflow"],
            [v[0] for v in result["violations"]],
            flush=True,
        )

    def jump():
        p.keyboard.press("Control+Shift+k")
        field = p.get_by_label("查找项目和功能")
        expect(field).to_be_focused()
        return field

    def find(name):
        field = jump()
        field.fill(name)
        field.press("Enter")

    try:
        p.goto(f"http://127.0.0.1:{args.port}")
        p.locator(".adStart:enabled").wait_for()
        p.locator(".viewportLoading").wait_for(state="hidden")
        find("界面偏好")
        for token in ["增强", "紧凑", "减少"]:
            button(token).click()
        pref_selector = "html[data-ft-contrast][data-ft-spacing][data-ft-motion]"
        expect(p.locator(pref_selector)).to_have_count(1)
        pref_rows = p.locator(".displayPrefs .prefRow")
        expect(pref_rows).to_have_count(3)
        capture("preferences")
        dismiss()
        p.reload()
        p.locator(".adStart:enabled").wait_for()
        expect(p.locator(pref_selector)).to_have_count(1)
        p.locator(".viewportLoading").wait_for(state="hidden")
        capture("contrast")
        if args.width >= 1200:
            with p.expect_popup() as event:
                p.keyboard.press("Control+Shift+8")
            child = event.value
            child.locator(".prodFind input").wait_for()
            expect(child.locator(pref_selector)).to_have_count(1)
            find("界面偏好")
            button("恢复默认").click()
            expect(child.locator(pref_selector)).to_have_count(0)
            dismiss()
            child.close()
            p.locator(".prodFind input").wait_for()
        else:
            find("界面偏好")
            button("恢复默认").click()
            dismiss()
        field = jump()
        field.press("Alt+4")
        expect(button("工具")).to_have_attribute("aria-pressed", "true")
        expect(p.locator("#jumpOptions [role=option]").first).to_be_visible()
        field.press("PageDown")
        assert field.get_attribute("aria-activedescendant") != "jump0"
        field.fill("ＤＸＦ")
        expect(p.locator("#jump0")).to_contain_text(re.compile("dxf", re.IGNORECASE))
        capture("jump-tools")
        field.press("Escape")
        expect(field).to_have_value("")
        dismiss()

        nav("模型")
        host = p.locator(".canvas")
        p.locator(".viewportLoading").wait_for(state="hidden")
        for key, pose in [
            ("x", "侧视图"),
            ("Shift+x", "左视角"),
            ("y", "+Y 视角"),
            ("Shift+y", "−Y 视角"),
            ("z", "正视图"),
            ("Shift+z", "背视图"),
            ("Home", "三维视角"),
        ]:
            host.press(key)
            expect(p.locator(".cameraSelect > button")).to_contain_text(pose)
        p.locator(".cameraSelect > button").click()
        capture("axis")
        button("从 +X 轴观察").click()
        expect(host).to_be_focused()
        host.press("Home")
        p.locator("header .primary").click()
        with p.expect_download() as dl:
            p.locator(".exports a[download$='model.step']").click()
        assert dl.value.path().read_bytes().startswith(b"ISO-10303-21;")
        expect(p.locator(".exports [data-status=sent]")).to_have_count(1)
        capture("download")
        dismiss()
        expect(p.locator("header .primary")).to_be_focused()

        nav("工业工程")
        p.locator(".ie nav").get_by_text("孔位", exact=True).click()
        p.get_by_label("定位孔位", exact=True).select_option("1")
        button("设为基准").click()
        p.get_by_label("定位孔位", exact=True).select_option("5")
        expect(p.locator(".iePair b")).to_have_text("孔心距 108 mm")
        expect(p.locator(".ieTable tr[data-pinned=true]")).to_have_count(1)
        p.locator(".ieReadback tbody tr[data-chosen=true] button").press("Home")
        expect(p.locator(".iePair b")).to_have_text("孔心距 54 mm")
        p.get_by_label("定位孔位", exact=True).select_option("3")
        p.get_by_label("定位孔位", exact=True).focus()
        p.locator(".ieReadback").evaluate(
            """panel=>{
              const body=panel.closest('.ieBody');
              body.scrollTop+=panel.getBoundingClientRect().top-body.getBoundingClientRect().top-8;
            }"""
        )
        assert p.locator(".ieReadback").evaluate(
            """panel=>{
              const a=panel.querySelector('figure').getBoundingClientRect();
              const b=panel.querySelector('.iePair').getBoundingClientRect();
              return b.bottom<=a.top || a.bottom<=b.top;
            }"""
        )
        expect(p.locator(".iePair b")).to_be_in_viewport()
        capture("distance")
        button("清除基准").click()
        expect(p.locator(".ieSpanLine")).to_have_count(0)

        nav("复核交接")
        p.get_by_label("筛选意见").select_option("all")
        search = p.get_by_label("检索复核意见")
        search.fill("原图 更新")
        expect(p.locator("p.ho-note")).to_have_count(1)
        capture("review-search")
        search.press("Escape")
        expect(p.locator("p.ho-note")).to_have_count(2)
        nav("项目台")
        expect(p.locator(".desk-zoom").nth(2)).to_be_visible()
        p.get_by_label("项目排序").select_option("name")
        p.locator(".desk-hit").first.press("Space")
        look = p.locator(".desk-look")
        old = look.locator("h3").inner_text()
        p.keyboard.press("ArrowRight")
        expect(look.locator("h3")).not_to_have_text(old)
        p.wait_for_function(
            "()=>!document.querySelector('.desk-look video') || document.querySelector('.desk-look video').readyState>=2"
        )
        capture("preview")
        button("上一项预览").click()
        expect(look.locator("h3")).to_have_text(old)
        dismiss()
        expect(p.locator(".desk-hit").first).to_be_focused()
        nav("制作中心")
        nav("项目台")
        expect(p.get_by_label("项目排序")).to_have_value("name")

        find("新建项目")
        form = p.locator("dialog[open] form")
        text = form.locator("textarea")
        submit = form.get_by_role("button", name="创建项目")
        text.fill("工业方案。" * 25)
        expect(submit).to_be_disabled()
        text.fill("用户原文。第二镜！")
        expect(p.locator("#shotEstimate")).to_contain_text("2 / 24")
        form.locator("input[type=file]").set_input_files(
            {
                "name": "sample.md",
                "mimeType": "text/markdown",
                "buffer": b"file-for-local-qa",
            }
        )
        expect(submit).to_be_disabled()
        form.locator("input[value=text]").check()
        capture("choose-source")
        for key in ("text", "file"):
            form.locator("input[value=" + key + "]").check()
            with p.expect_response("**/api/new"):
                submit.click()
            expect(submit).to_be_enabled()
        assert len(samples) == 2
        assert (
            "用户原文".encode() in samples[0] and b"file-for-local-qa" not in samples[0]
        )
        assert (
            "用户原文".encode() not in samples[1] and b"file-for-local-qa" in samples[1]
        )
        assert not errors and not any(
            x["overflow"] or x["violations"] for x in captures
        )
        print(args.width, "workflow checks passed", flush=True)
    except Exception:
        p.screenshot(path=out / "failure.png")
        raise
    finally:
        (out / "report.json").write_text(
            json.dumps(
                {
                    "captures": captures,
                    "errors": errors,
                    "axe": bool(args.axe),
                    "multipart": len(samples),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        ctx.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--chrome")
    cli.add_argument("--width", type=int, default=1440)
    cli.add_argument("--height", type=int, default=940)
    cli.add_argument("--touch", action="store_true")
    cli.add_argument("--axe", type=Path)
    cli.add_argument("--port", type=int, required=True)
    cli.add_argument("--out", type=Path, required=True)
    args = cli.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=args.chrome,
            args=["--enable-unsafe-swiftshader", "--no-proxy-server"],
        )
        try:
            exercise(browser, args)
        finally:
            browser.close()
