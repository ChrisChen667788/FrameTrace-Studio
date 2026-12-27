"""Local smoke test. Uses generated colour frames and two simulated ballots only."""

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.paired86 import enroll, fingerprint, hashfile, seal, unblind, write
from tools.review_panel import paired, render


def exercise(folder, args):
    plan = folder / "input.json"
    enroll(Path(__file__).resolve().parents[1] / "docs/paired86.json", plan)
    frozen = json.loads(plan.read_text())
    data = {"digest": frozen["digest"], "results": {}}
    for src, color in zip(("local", "volcano"), ("navy", "orange")):
        film = folder / (src + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color={color}:s=160x90:d=0.6",
                "-c:v",
                "libx264",
                film,
            ],
            check=True,
        )
        for code, item in frozen["plan"]["tests"].items():
            data["results"].setdefault(code, {})[src] = {
                "input": fingerprint(item),
                "cap": item["cap"],
                "paid": 0,
                "minutes": 0,
                "attempts": 1,
                "ok": True,
                "receipt": "simulation",
                "file": film.name,
                "sha": hashfile(film),
            }
    write(folder / "record.json", data)
    bank = folder / "sealed"
    pin = seal(plan, folder / "record.json", bank)
    archive = bank / "review.zip"
    test = folder / "viewer.html"
    render(paired(archive, hashfile(archive)), test)
    assert "volcano.mp4" not in test.read_text()
    ballots = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=args.chrome, args=["--no-proxy-server"])
        if args.samples:
            p = b.new_page(viewport={"width": 1190, "height": 870})
            p.goto(args.samples.resolve().as_uri())
            expect(p.locator("#export")).not_to_be_visible()
            for i in range(3):
                p.locator("nav button").nth(i).click()
                p.wait_for_function(
                    "()=>[...document.querySelectorAll('video')].some(v=>v.offsetWidth&&v.readyState>=1&&Math.abs(v.duration-30)<.1)"
                )
            p.locator("nav button").first.click()
            p.screenshot(path=args.out / "calibration.png")
            p.close()
        for judge in ["Test01", "Test02"]:
            p = b.new_page(viewport={"width": 1200, "height": 930})
            p.goto(test.as_uri())
            p.locator("#judge").fill(judge)
            p.locator("#export").click()
            expect(p.locator("#notice")).to_contain_text("补齐")
            for i in range(3):
                p.locator("nav button").nth(i).click()
                for v in p.locator("video:visible").all():
                    v.evaluate("v=>{v.muted=true; return v.play()}")
                    p.wait_for_function("v=>v.ended", arg=v.element_handle())
                for n, score in enumerate(p.locator(".scores input:visible").all()):
                    score.fill(str(13 + n))
                p.locator("#reason").fill("演练计分 00:00，彩色占位片。")
            expect(p.locator("#progress")).to_contain_text("3 / 3")
            with p.expect_download() as received:
                p.locator("#export").click()
            file = folder / (judge + ".json")
            received.value.save_as(file)
            ballots.append(file)
            p.close()
        b.close()
    results = unblind(bank, pin, ballots, require_panel=True)
    assert len(results) == 3 and all(abs(v["delta"]) == 16 for v in results)
    for name in ("duplicate", "short", "score", "package", "missing"):
        item = json.loads(ballots[1].read_text())
        answer = next(iter(item["answers"].values()))
        if name == "duplicate":
            item["judge"] = "test01"
        if name == "short":
            answer["coverage"][1] = 0.8
        if name == "score":
            answer["A"] += 1
        if name == "package":
            item["package"] = "invalid"
        if name == "missing":
            item.pop("dimensions")
            item.pop("package")
        alt = folder / name
        write(alt, item)
        try:
            unblind(bank, pin, [ballots[0], alt], require_panel=True)
        except ValueError:
            continue
        raise AssertionError(name)
    (args.out / "simulation.json").write_text(
        json.dumps(
            {
                "simulation": True,
                "inputs": "synthetic color frames",
                "paired_tasks": 3,
                "synthetic_ballots": 2,
                "actual_participants": 0,
                "provider_calls": 0,
                "negative_cases": 5,
                "calibration_checked": bool(args.samples),
                "passed": True,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--out", type=Path, required=True)
    cli.add_argument("--samples", type=Path)
    cli.add_argument("--chrome")
    args = cli.parse_args()
    args.out.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as folder:
        exercise(Path(folder), args)
