"""Exercise local case previews without external calls or saving a task.

Use an isolated local workspace with synthetic projects and with model
integrations disabled. Screenshots will show the current project.
"""

import argparse
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

CASES = {
    "矿业": ("plant", "plant_disc", "45°"),
    "电力": ("power", "power_balance", "25 MWh"),
    "金融": ("bank", "bank_replay", "00:03"),
    "大模型": ("film", "film_scores", "88.9%"),
}
DELIVERY = ["film", "asset", "both"]


def run(browser, args):
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    root = f"http://127.0.0.1:{args.port}"
    context = browser.new_context(
        viewport={"width": args.width, "height": args.height},
        has_touch=args.width < 500,
        device_scale_factor=args.scale,
        service_workers="block",
    )
    page = context.new_page()
    if args.axe:
        page.add_init_script(path=args.axe)
    errors, calls, reviews, samples = [], [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def restrict(route):
        req = route.request
        parts = urlsplit(req.url)
        if parts.scheme in ("data", "blob"):
            return route.continue_()
        if parts.netloc == f"127.0.0.1:{args.port}":
            if req.method in ("GET", "HEAD"):
                return route.continue_()
            if req.method == "POST" and re.fullmatch(
                r"/api/director/[^/]+/\d+/brief", parts.path
            ):
                calls.append(req.post_data_json)
                return route.continue_()
        errors.append("Unexpected request outside preview")
        route.abort()

    context.route("**/*", restrict)

    def capture(name):
        page.mouse.move(0, 0)
        page.wait_for_timeout(400)
        page.screenshot(path=out / f"{name}.png")
        report = page.evaluate(
            """async check=>{
            const nodes="body,.caseStrip,#casePicker,.ftDirector,.ftScroll,.entryRule,.ftPreview";
            const overflow=[...document.querySelectorAll(nodes)]
              .filter(e=>e.clientWidth && e.scrollWidth-e.clientWidth>1)
              .map(e=>[e.className || e.id,e.scrollWidth-e.clientWidth]);
            const tags=["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"];
            const violations=check ? (await axe.run(document,{runOnly:{type:"tag",values:tags}}))
              .violations.map(v=>({id:v.id,nodes:v.nodes.slice(0,4).map(n=>n.target)})) : [];
            return {overflow,violations}
            }""",
            bool(args.axe),
        )
        print(name, report, flush=True)
        reviews.append({"name": name, **report})

    try:
        page.goto(root)
        strip = page.get_by_role("region", name="本地案例")
        strip.wait_for()
        # Retain a different pending brief in this context only.
        key = page.evaluate("""async ()=>{
          const p = await (await fetch("/api/p/" + localStorage.ftLast)).json();
          const key = "ft.director." + p.pid + "." + p.v + ".brief";
          sessionStorage.setItem(key,JSON.stringify({task:"private marker",source:"private note"}));
          return key
        }""")
        page.locator(".prodTitle").wait_for()
        capture("entry")
        toggle = strip.get_by_role("button", name="本地案例")
        toggle.click()
        expect(strip.locator("#casePicker")).to_be_hidden()
        toggle.click()
        expect(strip.locator("#casePicker")).to_be_visible()
        panel = page.locator("dialog[open]")
        task = panel.get_by_placeholder("例如，核对购电需求与净用电")
        field = panel.locator(".ftSource")
        switch = panel.get_by_role("button", name="换用我的资料")
        plan = panel.get_by_role("button", name="编排我的材料")

        def brief(button):
            before = len(calls)
            with page.expect_response("**/brief") as got:
                button.click()
            data = got.value.json()
            assert got.value.ok and not data["sent"]
            assert len(calls) == before + 1
            return data

        for delivery in DELIVERY:
            strip.get_by_label("案例交付目标").select_option(delivery)
            for domain, (code, step, fact) in CASES.items():
                result = brief(
                    strip.get_by_role("button", name=re.compile("^" + domain))
                )
                assert calls[-1] == {
                    "delivery": delivery,
                    "case": code,
                    "audience": "general",
                }
                assert result["sample"] and result["state"] == "draft"
                assert result["steps"][0]["id"] == step
                assert result["delivery"] == delivery
                assert ("成片" in result["outputs"]) == (delivery != "asset")
                assert ("可编辑工程" in result["outputs"]) == (delivery != "film")
                expect(panel.locator(".entryRule").first).to_contain_text(
                    result["domains"][0]["name"]
                )
                expect(panel.locator(".ftUnit").last).to_contain_text(fact)
                expect(panel.get_by_text(result["reason"], exact=True)).to_be_visible()
                expect(
                    panel.get_by_role("button", name="为首镜准备候选")
                ).to_have_count(0)
                samples.append([delivery, code, step])
                if delivery == "both" and code == "power":
                    capture("sample")
                switch.click()
                expect(task).to_have_value("")
                expect(field).to_have_value("")
                expect(panel.locator(".ftUnit")).to_have_count(0)
                if delivery == "both":
                    task.fill(domain)
                    source = "测点 17。\n\n复核读数 26。"
                    field.fill(source)
                    unclear = brief(plan)
                    assert unclear["state"] == "clarify" and not unclear["steps"]
                    task.fill(result["task"])
                    own = brief(plan)
                    assert not own["sample"] and own["source"] == source
                    assert "case" not in calls[-1] and calls[-1]["source"] == source
                    assert [x["line"] for x in own["units"]] == [1, 3]
                    if code == "power":
                        capture("sources")
                    panel.get_by_role("button", name="定位原文第 3 行").click()
                    expect(field).to_be_focused()
                    assert (
                        field.evaluate(
                            "el=>el.value.slice(el.selectionStart,el.selectionEnd)"
                        )
                        == "复核读数 26。"
                    )
                page.keyboard.press("Escape")
                panel.wait_for(state="hidden")
                assert (
                    page.evaluate("k=>JSON.parse(sessionStorage.getItem(k)).task", key)
                    == "private marker"
                )
        assert not errors and len(calls) == 20 and len(samples) == 12
        assert not any(view["overflow"] or view["violations"] for view in reviews)
    except Exception:
        page.screenshot(path=out / "failure.png")
        raise
    finally:
        (out / "report.json").write_text(
            json.dumps(
                {
                    "previews": samples,
                    "brief_requests": len(calls),
                    "errors": errors,
                    "screens": reviews,
                    "axe": bool(args.axe),
                    "width": args.width,
                    "scale": args.scale,
                    "evidence": "Scripted local UI. No user study or billing audit.",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        context.close()


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--port", type=int, required=True)
    cli.add_argument("--width", type=int, default=1440)
    cli.add_argument("--scale", type=float, default=1)
    cli.add_argument("--height", type=int, default=940)
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--axe", type=Path)
    cli.add_argument("--chrome")
    args = cli.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            executable_path=args.chrome,
            args=["--no-proxy-server", "--enable-unsafe-swiftshader"],
        )
        try:
            run(browser, args)
        finally:
            browser.close()
