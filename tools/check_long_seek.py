"""Seek a long, silent copy of the bundled four-shot heat lesson in Chrome."""

import argparse
import hashlib
import json
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

from check_timeline_perf import PID, ROOT, isolated, stat

LOOPS = 161
FRAMES = 572
TOTAL = LOOPS * FRAMES


def run(cmd, cwd):
    return subprocess.check_output(cmd, cwd=cwd, text=True)


def build(folder, heat):
    raw = heat / "movie.mp4"
    meta = json.loads((heat / "quality.json").read_text())
    assert meta["frames"] == FRAMES and meta["fps"] == 24 and len(meta["shots"]) == 4
    assert (
        raw.stat().st_size < 4 * 1024**2
        and shutil.disk_usage(folder).free
        > 3 * LOOPS * raw.stat().st_size + 160 * 1024**2
    )
    shutil.copyfile(heat / "project.json", folder / "project.json")
    if (heat / "poster.jpg").exists():
        shutil.copyfile(heat / "poster.jpg", folder / "poster.jpg")
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            raw,
            "-map",
            "0:v:0",
            "-c",
            "copy",
            "-an",
            "single.mp4",
        ],
        folder,
    )
    (folder / "list").write_text("file single.mp4\nduration 23.833333\n" * LOOPS)
    run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "concat",
            "-i",
            "list",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            "movie.mp4",
        ],
        folder,
    )
    probe = json.loads(
        run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,r_frame_rate,duration,nb_frames,start_pts,width,height",
                "-of",
                "json",
                "movie.mp4",
            ],
            folder,
        )
    )["streams"]
    assert len(probe) == 1 and int(probe[0]["nb_frames"]) == TOTAL
    assert (
        probe[0]["r_frame_rate"] == "24/1"
        and abs(float(probe[0]["duration"]) - TOTAL / 24) < 0.001
    )
    # n045 accepts a maximum of 1440 frames per source shot. Select four
    # windows of the original lesson across the reel and preserve their IDs.
    windows = []
    for shot, cycle in zip(meta["shots"], [0, 53, 107, 160], strict=True):
        start = shot["start_frame"] + cycle * FRAMES
        windows.append(
            {
                "id": shot["id"],
                "start_frame": start,
                "end_frame": start + shot["frames"],
                "frames": shot["frames"],
                "source": shot["source"],
            }
        )
    (folder / "quality.json").write_text(
        json.dumps(
            {
                "width": 1280,
                "height": 720,
                "fps": 24,
                "frames": TOTAL,
                "seconds": TOTAL / 24,
                "audio": False,
                "rendered": [],
                "reused": [x["id"] for x in windows],
                "checks": {
                    "verified_pts": 0,
                    "sample_frames": [],
                    "black_intervals_seconds": [],
                },
                "shots": windows,
                "theme": "graphite",
                "warnings": ["稀疏取样测试"],
            }
        )
    )
    return {
        "sample_sha256": hashlib.sha256(raw.read_bytes()).hexdigest(),
        "loops": LOOPS,
        "stream": probe[0],
        "bytes": (folder / "movie.mp4").stat().st_size,
        "windows": windows,
    }


# A frame callback reports the timestamp of a decoded frame submitted to
# the compositor. Match it to a pixel fingerprint of the corresponding frame
# in cycle 0. Browser readback and digest time are excluded from latency.
MAIN = """async targets=>{
 const v=document.querySelector('.screen video')
 v.pause()
 const c=document.createElement('canvas')
 c.width=320;c.height=180
 const g=c.getContext('2d',{willReadFrequently:true})
 const rows=[]
 for (const target of targets) {
   const started=performance.now()
   const result=await new Promise((ok,fail)=>{
     const timeout=setTimeout(()=>fail(new Error('decode timeout at '+target+' time '+v.currentTime+' state '+v.readyState)),5000)
     const listen=(_,m)=>{
       if(Math.round(m.mediaTime*24)===target){
         clearTimeout(timeout)
         ok({frame:target,mediaTime:m.mediaTime,ms:+(performance.now()-started).toFixed(2)})
       } else v.requestVideoFrameCallback(listen)
     }
     v.requestVideoFrameCallback(listen)
     v.currentTime=(target+.5)/24
   })
   g.drawImage(v,0,0,320,180)
   const digest=await crypto.subtle.digest('SHA-256',g.getImageData(0,0,320,180).data)
   result.pixel_sha256=Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,'0')).join('')
   rows.push(result)
 }
 return rows
}"""

DUAL = """async ({target,source,n,reference})=>{
 const input=document.querySelector('.tl8-scrub input')
 const put=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set
 const start=performance.now()
 for(let i=0;i<n;i++){
    put.call(input,i===n-1?target:(target+317*(i+1))%572)
    input.dispatchEvent(new Event('input',{bubbles:true}))
 }
 while(performance.now()-start<10000){
   const both=[...document.querySelectorAll('.tl8 video')]
   if(+input.value===target&&both.length===2&&both.every(v=>v.paused&&!v.seeking&&v.readyState>=2&&Math.floor(v.currentTime*24)===source)){
      const elapsed=+(performance.now()-start).toFixed(2)
      const pixels=[]
      for(const v of both){
        const c=document.createElement('canvas')
        c.width=320;c.height=180
        const g=c.getContext('2d',{willReadFrequently:true})
        g.drawImage(v,0,0,320,180)
        const hash=await crypto.subtle.digest('SHA-256',g.getImageData(0,0,320,180).data)
        pixels.push(Array.from(new Uint8Array(hash),b=>b.toString(16).padStart(2,'0')).join(''))
      }
      if(pixels.every(p=>p===reference))return {target,source,n,ms:elapsed,pixels}
   }
   await new Promise(r=>requestAnimationFrame(r))
 }
 throw Error('dual seek timeout at '+target)
}"""


def check(ctx, url, out):
    from playwright.sync_api import expect

    base = f"{url}/api/studio/{PID}/1/"
    response = ctx.request.post(
        base + "run/n045", data={}, headers={"x-frametrace": "local"}
    )
    assert response.ok, response.text()[:260]
    doc = ctx.request.get(base + "runs/" + response.json()["rid"]).json()["result"][
        "data"
    ]["document"]
    assert doc["frames"] == FRAMES and len(doc["cuts"]) == 4 and not doc["independent"]
    page = ctx.new_page()
    page.set_default_timeout(15000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)[:280]))
    page.goto(url, wait_until="domcontentloaded")
    page.locator("aside .studio-switch button:visible").first.click()
    page.wait_for_timeout(400)
    if errors:
        raise RuntimeError(errors)
    print("screen video elements", page.locator(".screen video").count(), flush=True)
    page.wait_for_function("()=>document.querySelector('.screen video')?.readyState>=2")
    print("main ready", flush=True)
    offsets = [31, 187, 334, 458, 83, 256, 400, 571]
    reference = page.evaluate(MAIN, offsets)
    hashes = {x["frame"]: x["pixel_sha256"] for x in reference}
    assert len(set(hashes.values())) >= 4
    cycles = [
        154,
        11,
        117,
        37,
        80,
        146,
        26,
        128,
        17,
        87,
        130,
        1,
        91,
        20,
        148,
        61,
        139,
        52,
        101,
        18,
        114,
        63,
        9,
        160,
    ]
    distant = page.evaluate(
        MAIN,
        [cycle * FRAMES + offsets[i % len(offsets)] for i, cycle in enumerate(cycles)],
    )
    assert all(x["pixel_sha256"] == hashes[x["frame"] % FRAMES] for x in distant)
    assert distant[-1]["frame"] == TOTAL - 1
    print("main passed", stat([x["ms"] for x in distant]), flush=True)
    page.screenshot(path=out / "main-tail.png")
    page.locator(
        "aside .studio-switch button:visible,.compactNav button:visible"
    ).filter(has_text="精剪").first.click()
    page.locator(".ft6-nav button").nth(3).click()
    root = page.locator(".tl8[aria-label=四轨时间线]")
    root.locator(".tl8-heads button").nth(1).click()
    expect(root.locator("video")).to_have_count(2)
    dual = []
    for n in [1, 20]:
        for i in [3, 0, 2, 1, 0, 3, 1, 2]:
            target = offsets[i + 4 * (len(dual) // 4 % 2)]
            source = target + [0, 53, 107, 160][i] * FRAMES
            item = page.evaluate(
                DUAL,
                {
                    "target": target,
                    "source": source,
                    "n": n,
                    "reference": hashes[target],
                },
            )
            assert item["pixels"] == [hashes[target]] * 2, (item, hashes[target])
            dual.append(item)
    print("dual passed", flush=True)
    root.press("z")
    root.locator(".tl8-lane button[data-active=true]").focus()
    page.keyboard.press("End")
    page.wait_for_function(
        "()=>[...document.querySelectorAll('.tl8 video')].every(v=>!v.seeking&&v.readyState>=2&&Math.floor(v.currentTime*24)===92091)"
    )
    page.screenshot(path=out / "dual-tail.png")
    page.keyboard.press("ArrowLeft")
    expect(root.locator(".tl8-scrub input")).to_have_value("570")
    page.keyboard.press("Home")
    expect(root.locator(".tl8-scrub input")).to_have_value("0")
    page.keyboard.press("l")
    page.wait_for_function("()=>+document.querySelector('.tl8-scrub input').value>6")
    page.locator(".ft6-nav button").first.focus()
    expect(root.locator(".tl8-shuttle [role=status]")).to_contain_text("巡帧")
    page.wait_for_timeout(50)
    f = root.locator(".tl8-scrub input").input_value()
    page.wait_for_timeout(180)
    expect(root.locator(".tl8-scrub input")).to_have_value(f)
    assert not errors, errors
    return {
        "reference": reference,
        "main": distant,
        "main_decoded_ms": stat([x["ms"] for x in distant]),
        "dual": dual,
        "dual_single_ms": stat([x["ms"] for x in dual if x["n"] == 1]),
        "dual_burst_ms": stat([x["ms"] for x in dual if x["n"] > 1]),
        "end_left_home_focus": True,
        "paused_on_blur": True,
    }


def main():
    from playwright.sync_api import sync_playwright

    p = argparse.ArgumentParser()
    p.add_argument("--python", type=Path, default=ROOT / ".venv/bin/python")
    for k in ("ui", "heat", "out"):
        p.add_argument("--" + k, type=Path, required=True)
    p.add_argument("--chrome")
    args = p.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ft-long-") as stage:
        folder = Path(stage)
        evidence = build(folder, args.heat.resolve())
        print(evidence["stream"], flush=True)
        with (
            isolated(args, args.ui.resolve(), folder) as url,
            sync_playwright() as driver,
        ):
            browser = driver.chromium.launch(
                executable_path=args.chrome,
                args=["--no-proxy-server", "--disable-background-networking"],
            )
            try:
                ctx = browser.new_context(viewport={"width": 1440, "height": 1080})
                evidence.update(
                    platform=platform.system() + " " + platform.machine(),
                    browser=browser.version,
                    index_sha256=hashlib.sha256(
                        (args.ui / "index.html").read_bytes()
                    ).hexdigest(),
                )
                evidence.update(check(ctx, url, args.out))
                ctx.close()
            except Exception as exc:
                print("Failed", str(exc)[:280], flush=True)
                raise
            finally:
                browser.close()
    assert not folder.exists()
    evidence["temporary_media_removed"] = True
    (args.out / "long-seek.json").write_text(json.dumps(evidence, indent=2))
    print("ok", evidence["dual_single_ms"], evidence["dual_burst_ms"])


if __name__ == "__main__":
    main()
