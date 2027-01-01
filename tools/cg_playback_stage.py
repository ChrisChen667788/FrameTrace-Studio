"""Single-process editorial playback, partial output, and independent local readback."""

import argparse
import contextlib
import html
import json
from pathlib import Path
from time import perf_counter_ns

from frametrace.advisor.cases_core import integer, need, sha
from frametrace.cg_edit_next import Index, rate, signature
from frametrace.cg_playback_stage import (
    FrameStore,
    binding,
    decode,
    file_hash,
    identity,
    pin,
    prepare,
    read_small,
)
from frametrace.cg_playback_stage_media import (
    Playback,
    audio_cut,
    check_reel,
    compare_pixels,
    dialogue,
    encode,
    peaks,
    plan,
    scan,
    segment,
    verify_segment,
    wipe,
)
from frametrace.cg_render import checked_volume
from frametrace.power_review.common import fields, sha256, wave_data
from tools.cg_edit_next import _pack


def load(path):
    return json.loads(read_small(path, 64 * 1024**2))


def write(path, data):
    with path.open("x") as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False)


def indexed_files(root):
    files = {}
    for p in sorted(root.iterdir()):
        if p.name != "receipt.json":
            files[p.name] = {"size": identity(p)[2], "sha256": file_hash(p)}
    return files


def receipt(root):
    doc = {"files": indexed_files(root), "signed_off": False}
    write(root / "receipt.json", doc)
    return signature(doc)


def open_checked(root, expected):
    doc = load(root / "receipt.json")
    need(signature(doc) == sha(expected) and doc["signed_off"] is False, "清单版本不符")
    need(indexed_files(root) == doc["files"], "产物错版、替换或缺失")
    return load(root / "playback.json")


def original_match(path, ref, store):
    need(file_hash(path) == ref["file"], "片源错误")
    n = ref["frames"]
    with contextlib.closing(decode(path, store.width, store.height, n)) as raw:
        return compare_pixels(raw, (store.frame(i) for i in range(n)))


def website_movie(player, wav, path):
    encode(player, 0, player.end, wav, path, web=True)
    check_reel(
        path, player.store.width, player.store.height, player.fps, player.end, web=True
    )
    return file_hash(path)


def chapter_map(player, jobs):
    chapters = []
    for c in player.index.tracks["V1"]:
        a, b = c["start"], c["stop"]
        touched = sum(max(0, min(b, y) - max(a, x)) for x, y in jobs)
        chapters.append(
            {
                "id": c["id"],
                "label": c.get("label", c["id"]),
                "frame": a,
                "stop": b,
                "seconds": float(a / rate(player.fps)),
                "dirty": touched,
            }
        )
    return chapters


def viewer(fps, frames, chapters, conflicts):
    buttons = "".join(
        f'<button data-t="{row["frame"]}">{html.escape(row["label"])} · {row["dirty"]} 帧改动</button>'
        for row in chapters
    )
    warnings = "".join(
        f'<button data-t="{x["range"][0]}">{html.escape(x["clip"])} · [{x["range"][0]}, {x["range"][1]})</button>'
        for x in conflicts
    )
    return f'''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>镜证 · 代理复核</title>
<style>body{{background:#14181f;color:#dce5ed;font:15px/1.55 system-ui;max-width:900px;margin:3vw auto;padding:1rem}}video,input{{width:100%}}button{{background:#273341;border:1px solid #627185;color:inherit;padding:10px 16px;border-radius:5px;margin:5px}}button:hover,button:focus{{outline:2px solid #6cd5c6}}output{{font-variant-numeric:tabular-nums}}small{{color:#b6c8dc}}</style>
<h1>代理复核</h1><p>低分辨率工作拷贝 · 仅对白 · 未签收</p>
<video src="review.mp4" controls preload="metadata" playsinline></video>
<input type="range" min="0" max="{integer(frames, 1) - 1}" value="0" step="1" aria-label="记录帧">
<button id="prev">上一帧</button><button id="next">下一帧</button> <output></output>
<h2>跳转到镜头</h2>{buttons}<h2>源机位待查</h2>{warnings or "无"}
<p><small>浏览器定位为近似值。逐帧判断请查校验报告及无损片段。</small></p>
<script>
const video=document.querySelector("video"),bar=document.querySelector("input"),fps={float(rate(fps))},count={frames};
function show(t){{bar.value=t;document.querySelector("output").textContent="F"+t+" / "+(count-1)}}
function jump(t){{t=Math.max(0,Math.min(count-1,t));video.pause();video.currentTime=(t+.25)/fps;show(t)}}
document.querySelectorAll("[data-t]").forEach(b=>b.onclick=()=>jump(+b.dataset.t));
document.querySelector("#prev").onclick=()=>jump(+bar.value-1);
document.querySelector("#next").onclick=()=>jump(+bar.value+1);
bar.oninput=()=>jump(+bar.value);
video.ontimeupdate=()=>show(Math.min(count-1,Math.floor(video.currentTime*fps)));
show(0);
</script></html>'''


def benchmark(p, ref, store, n=10000):
    integer(n, 2, 30000)
    size = min(120, ref["frames"])
    timeline = {
        "assets": {"camera": p["assets"]["camera"]},
        "clips": [
            {
                "id": f"v{i}",
                "track": "V1",
                "asset": "camera",
                "speed": 1,
                "src": (i * 53) % (ref["frames"] - size + 1),
                "start": i * size,
                "stop": (i + 1) * size,
            }
            for i in range(n)
        ],
        "fps": ref["fps"],
        "locks": [],
    }
    build = perf_counter_ns()
    player = Playback(timeline, ref, store)
    duration = (perf_counter_ns() - build) / 1e6

    def run(sequence):
        times = []
        hits, misses = store.hits, store.misses
        for t in sequence:
            start = perf_counter_ns()
            raw = player.show(t)
            times.append((perf_counter_ns() - start) / 1000)
            expected = timeline["clips"][t // size]["src"] + t % size
            need(sha256(raw) == store.frames[expected][2], "定位帧不符")
        times.sort()
        return {
            "operations": len(times),
            "median_us": times[len(times) // 2],
            "p99_us": times[int(len(times) * 0.99)],
            "hits": store.hits - hits,
            "misses": store.misses - misses,
        }

    return {
        "clips": n,
        "frames": n * size,
        "build_ms": duration,
        "scattered": run(i * 65537 % (n * size) for i in range(300)),
        "nearby": run(i % min(20, size) for i in range(2000)),
        "cache_peak_bytes": store.peak,
        "cache_budget_bytes": store.budget,
        "scope": "RGB proxy fetch on CPU, no GUI or screen display",
    }


def trial(project, recipe, ref, store, pcm, wav, out):
    """Preflight every previewed range against authoritative timeline commit."""
    player = Playback(project, ref, store)
    proposal = player.drag(recipe["operations"], recipe["base"])
    need(proposal["changed"], "移源无有效变化")
    start = proposal["changed"][0][0]
    preview = player.show(start)
    split = wipe(store, player.show(start, True), preview, store.width // 2)
    edited = player.commit(project)
    tasks = plan(project, edited, recipe=recipe)
    need(tasks["dirty_ranges"] == proposal["changed"], "预览与实际重排不一致")
    final = Playback(edited, ref, store)
    need(final.show(start) == preview, "预览回读有偏差")
    split.save(out / "wipe.png")
    write(out / "timeline.json", edited)
    write(out / "qc.json", scan(final))
    write(out / "waveform.json", peaks(pcm, min(720, len(pcm) // 2)))
    result = [segment(final, pcm, a, b, out) for a, b in tasks["jobs"]]
    movie = website_movie(final, wav, out / "review.mp4")
    chapters = chapter_map(final, tasks["jobs"])
    write(out / "chapters.json", chapters)
    with (out / "review.html").open("x") as f:
        f.write(viewer(final.fps, final.end, chapters, tasks["source_view_conflicts"]))
    return {
        **tasks,
        "segments": result,
        "verified_frames": sum(x["frames"] for x in result),
        "verified_samples": sum(x["samples"] for x in result),
        "dirty_frames": sum(b - a for a, b in tasks["dirty_ranges"]),
        "recipe": recipe,
        "origin": signature(project),
        "revision": signature(edited),
        "review_mp4": movie,
        "signed_off": False,
    }


def reproduce(project, pcm, ref, store, out, report):
    edited = load(out / "timeline.json")
    need(
        report["origin"] == signature(project)
        and report["revision"] == signature(edited),
        "时间线换版",
    )
    tasks = plan(project, edited, recipe=report.get("recipe"))
    need(all(report[k] == v for k, v in tasks.items()), "重排计划不一致")
    player = Playback(edited, ref, store)
    checks = [
        verify_segment(player, pcm, a, b, out / f"cut-{a:06d}-{b:06d}.mkv")
        for a, b in tasks["jobs"]
    ]
    need(checks == report["segments"], "回读片段不一致")
    for a, b in tasks["jobs"]:
        wav = out / f"cut-{a:06d}-{b:06d}.wav"
        need(
            read_small(wav, 60 * 1024**2)
            == wave_data(audio_cut(pcm, a, b, player.fps), 48000),
            "局部独立声轨不一致",
        )
    need(
        report["signed_off"] is False
        and report["dirty_frames"]
        == report["verified_frames"]
        == sum(c["frames"] for c in checks)
        and report["verified_samples"] == sum(c["samples"] for c in checks)
        and report["source_frames"]
        == report["proxy_frames"]
        == len(store.frames)
        == ref["frames"]
        and report["source_sha256"] == ref["file"]
        and (report["proxy_width"], report["proxy_height"])
        == (store.width, store.height),
        "报告统计不一致",
    )
    need(
        load(out / "chapters.json") == chapter_map(player, tasks["jobs"])
        and load(out / "waveform.json") == peaks(pcm, min(720, len(pcm) // 2)),
        "章节或波形不符",
    )
    check_reel(
        out / "review.mp4", store.width, store.height, player.fps, player.end, web=True
    )
    need(report["review_mp4"] == file_hash(out / "review.mp4"), "预览换版")
    need(load(out / "qc.json") == scan(player), "帧表复算不一致")
    return {
        "checked_frames": sum(x["frames"] for x in checks),
        "checked_samples": sum(x["samples"] for x in checks),
        "reviewed_proxy_frames": player.end,
        "signed_off": False,
    }


def _folder(out, root):
    need(
        out == out.resolve()
        and root / "projects" in out.parents
        and out.parent.stat().st_dev == root.stat().st_dev
        and not out.exists(),
        "限定已绑定外盘 projects 新目录",
    )
    out.mkdir(mode=0o700)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    do = actions.add_parser("edit")
    check = actions.add_parser("verify")
    bench = actions.add_parser("bench")
    for cmd in (do, check):
        cmd.add_argument("source", type=Path)
        cmd.add_argument("checksums", type=Path)
        cmd.add_argument("camera", type=Path)
        cmd.add_argument("package", type=Path)
        cmd.add_argument("pin")
    do.add_argument("recipe", type=Path)
    do.add_argument("out", type=Path)
    do.add_argument("--width", type=int, default=320)
    for cmd in (check, bench):
        cmd.add_argument("folder", type=Path)
        cmd.add_argument("digest")
    bench.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    root = checked_volume()
    need(root is not None, "请先绑定外盘")
    if args.action == "bench":
        need(
            not args.out.resolve().is_relative_to(args.folder.resolve()),
            "基准输出不得写入原包",
        )
    if args.action != "bench":
        project = _pack(args.package, args.pin)
        wav = args.package / "voice.wav"
        manifest = load(args.package / "manifest.json")
        need(signature(manifest) == args.pin, "原包变化")
        pcm = dialogue(wav, project, manifest["voice.wav"]["sha256"])
        ref = binding(
            project, args.camera, args.source, pin(args.source, args.checksums)
        )
    if args.action == "edit":
        recipe = fields(load(args.recipe), "operations base")
        preview = Index(project).preview_slips(recipe["operations"], recipe["base"])
        need(set(preview["changed"]) == {"V1"}, "没有有效主轨变化或包含其他轨")
        _folder(args.out, root)
        table = prepare(args.source, ref, args.out, args.width)
        write(args.out / "source.json", ref)
        with FrameStore(args.out / "proxy.rgbz", table, ref, signature(table)) as store:
            report = trial(project, recipe, ref, store, pcm, wav, args.out)
            need(
                file_hash(wav) == manifest["voice.wav"]["sha256"]
                and file_hash(args.source) == ref["file"],
                "原件变化",
            )
            report.update(
                source_frames=ref["frames"],
                proxy_frames=len(store.frames),
                proxy_width=store.width,
                proxy_height=store.height,
                cache_peak_bytes=store.peak,
                cache_budget_bytes=store.budget,
                proxy_index=store.key,
                source_sha256=ref["file"],
            )
            write(args.out / "playback.json", report)
        result = {"digest": receipt(args.out), "signed_off": False}
    else:
        report = open_checked(args.folder, args.digest)
        meta = load(args.folder / "source.json")
        table = load(args.folder / "proxy.json")
        with FrameStore(
            args.folder / "proxy.rgbz", table, meta, report["proxy_index"]
        ) as store:
            if args.action == "verify":
                need(ref == meta, "源媒体或计划不符")
                result = reproduce(project, pcm, ref, store, args.folder, report)
                result["decoded_source_frames"] = ref["frames"]
                result["source_rgb"] = original_match(args.source, ref, store)
                need(
                    file_hash(wav) == manifest["voice.wav"]["sha256"]
                    and file_hash(args.camera) == ref["camera"]
                    and file_hash(args.source) == ref["file"]
                    and open_checked(args.folder, args.digest) == report,
                    "回读期间文件变化",
                )
            else:
                _folder(args.out, root)
                result = benchmark(load(args.folder / "timeline.json"), meta, store)
                write(args.out / "benchmark.json", result)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
