"""Replay an explicit synthetic fixture. Keep the expected labels separate from inspect()."""

import argparse
import hashlib
import json
import os
import subprocess
from html import escape
from pathlib import Path
from urllib.parse import quote

from PIL import Image, ImageChops

from frametrace.media_next import local, picture
from tools.picture_review_corpus import (
    CASES,
    COUNT,
    SIZE,
    contract,
    digest,
    position,
    render,
    truth,
    write,
)


def validate(root, pin):
    manifest = root / "manifest.json"
    if digest(manifest) != pin:
        raise ValueError("样本清单摘要与留档不符")
    entries = json.loads(manifest.read_text(encoding="utf8"))
    expected = {"truth.json"} | {
        f"{c}.{s}" for c in CASES for s in ("mov", "probe.json", "json")
    }
    if set(entries) != expected:
        raise ValueError("样本清单条目不符")
    for name in expected:
        path = root / name
        if path.is_symlink() or digest(path) != entries[name]:
            raise ValueError(f"样本内容变化 {name}")
    if local.read_json(root / "truth.json") != truth():
        raise ValueError("样本预期已变更")
    for case in CASES:
        if local.read_json(root / f"{case}.json") != contract(case, root / "clean.mov"):
            raise ValueError("检测合同变化")


def differences(labels, rows):
    expected = {(i, tag) for tag, indices in labels.items() for i in indices}
    actual = {(r["frame"], tag) for r in rows for tag in r["issues"]}
    return {
        "hits": sorted(expected & actual),
        "misses": sorted(expected - actual),
        "false_alarms": sorted(actual - expected),
    }


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]


def seek_roundtrip(movie, rows, folder):
    # Seek on the actual MOV, from a fresh process each time. No cached PNG reads.
    seeks = []
    for step, i in enumerate((11, 23, 11)):
        when = f"{i / 24:.6f}"
        pixels = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-protocol_whitelist",
                "file",
                "-f",
                "mov",
                "-enable_drefs",
                "0",
                "-use_absolute_path",
                "0",
                "-ss",
                when,
                "-i",
                str(movie.resolve()),
                "-frames:v",
                "1",
                "-pix_fmt",
                "rgb24",
                "-f",
                "rawvideo",
                "pipe:1",
            ],
            timeout=15,
        )
        actual = hashlib.sha256(pixels).hexdigest()
        name = f"seek-{step}-{i}.png"
        Image.frombytes("RGB", SIZE, pixels).save(folder / name)
        seeks.append(
            {
                "frame": i,
                "seconds": when,
                "image": name,
                "actual": actual,
                "sequential": rows[i]["sha256"],
                "matches": actual == rows[i]["sha256"],
            }
        )
    write(folder / "seek.json", seeks)
    return (
        all(item["matches"] for item in seeks)
        and seeks[0]["actual"] != seeks[1]["actual"]
    )


def audit(case, root, folder, report):
    labels = truth()["frame_labels"][case]
    stream = truth()["stream_issues"].get(case, [])
    video = report["video"]
    rows = read_lines(folder / "frames.jsonl")
    spans = read_lines(folder / "runs.jsonl")
    result = differences(labels, rows)
    flagged = {i for frames in labels.values() for i in frames}
    windows = report["contract"]["video"]["events"]
    checks = {
        "timing": video["first_contract_drift"] == (25 if case == "vfr" else None),
        "shots": [(s["start"], s["end"]) for s in video["shots"]]
        == [(0, 36), (36, 72)],
        "events": [{k: e[k] for k in ("id", "start", "end")} for e in video["events"]]
        == windows,
        "windows": all(
            w["decoded"] == w["end"] - w["start"]
            and w["flagged_frames"]
            == len(flagged.intersection(range(w["start"], w["end"])))
            for w in [*video["shots"], *video["events"]]
        ),
        "source": digest(root / f"{case}.mov") == report["source_sha256"],
        "order": [r["frame"] for r in rows] == list(range(COUNT))
        and video["decoded"] == COUNT,
        "diagnostics": sorted(report["issues"]) == sorted([*labels, *stream]),
        "state": report["state"] == ("blocked" if labels or stream else "review")
        and report["independent_acceptance"] is False,
        "coverage": video["coverage_complete"] == (not stream),
        "runs": sorted(
            (s["issue"], i) for s in spans for i in range(s["start"], s["end"])
        )
        == sorted((tag, i) for tag, frames in labels.items() for i in frames),
    }
    pts = sorted(
        p["pts"] for p in local.read_json(root / f"{case}.probe.json")["packets"]
    )
    heat = Image.new("RGB", SIZE)
    evidence = []
    for r in rows:
        i = r["frame"]
        if r["shot_start"] != (0 if i < 36 else 36) or set(r["events"]) != {
            w["id"] for w in windows if w["start"] <= i < w["end"]
        }:
            checks[f"window@{i}"] = False
        if r["ms"] != round(pts[i] / 24, 3):
            checks[f"pts@{i}"] = False
        # Compare the lossless decodes with the actual synthetic inputs. PQ is lossy.
        if case == "pq":
            continue
        im = render(case, i)
        if hashlib.sha256(im.tobytes()).hexdigest() != r["sha256"]:
            checks[f"pixels@{i}"] = False
        if case == "occluded":
            x = position(i)
            box = (x, 64, x + 56, 112)
            delta = ImageChops.difference(im, render("clean", i)).crop(box)
            peak = max(c[1] for c in delta.getextrema())
            if r["protect_box"] != list(box) or r["max_delta"] != peak:
                checks[f"track@{i}"] = False
            mask = Image.new("RGB", SIZE)
            mask.paste(delta, box)
            heat = ImageChops.lighter(heat, mask)
        if r["issues"] or any(i in indices for indices in labels.values()):
            evidence.append({"frame": i, "ms": r["ms"], "issues": r["issues"]})
    if case == "occluded":
        checks["seek"] = seek_roundtrip(root / "occluded.mov", rows, folder)
        with Image.open(folder / "occlusion-map.png") as actual:
            checks["heatmap"] = (
                actual.size == SIZE and actual.tobytes() == heat.tobytes()
            )
    result.update(
        state=report["state"],
        issues=report["issues"],
        decoded=video["decoded"],
        failed_checks=[k for k, ok in checks.items() if not ok],
        evidence=evidence,
    )
    return result


def index(root, output, score):
    path = quote(os.path.relpath(root, output))
    names = [
        "正常切镜",
        "低速平移",
        "冻结及黑场",
        "跟随框遮挡",
        "变帧率",
        "10 位 PQ 标记",
    ]
    parts = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>镜证 · 逐帧样本复测</title>
<style>body{max-width:960px;margin:3em auto;padding:0 1em;background:#f6f8f9;color:#12303b;
font:16px/1.65 system-ui,sans-serif}a{color:#09665b}article{background:white;border:1px solid #cbd9dd;
padding:1em 1.4em;margin:1em 0;border-radius:10px}img{max-width:100%}h2{margin:0}summary{cursor:pointer}
pre{white-space:pre-wrap}</style><main><h1>镜证 · 第 68 项逐帧复测</h1>
<p>合成回归样片，每片 72 帧。以帧号和问题类别配对统计。VFR 和 PQ 单列流级拦截。人工签收待办。</p>""",
        f'<a href="{path}/truth.json">固定预期</a> · <a href="score.json">误报漏检明细</a>',
        f"<h2>{'全部符合预设' if score['matches'] else '复测有差异'}</h2>",
    ]
    for name, (case, result) in zip(names, score["cases"].items(), strict=True):
        parts.append(f"<article><h2>{name} · {escape(result['state'])}</h2>")
        parts.append(
            f'<a href="{path}/{case}.mov">原视频</a> · <a href="{path}/{case}.probe.json">探针</a> · '
            f'<a href="{case}/review.json">回执</a> · <a href="{case}/frames.jsonl">逐帧</a> · '
            f'<a href="{case}/runs.jsonl">故障段</a>'
        )
        parts.append(
            f"<p>命中 {len(result['hits'])}　误报 {len(result['false_alarms'])}　漏检 {len(result['misses'])}　"
            f"{escape(' / '.join(result['issues']))}</p>"
        )
        if result["failed_checks"]:
            parts.append(f"<p>差异　{escape(', '.join(result['failed_checks']))}</p>")
        if case == "vfr":
            parts.append(
                "<p>相对 24 fps 合同的首个异常在 F25。pts@1 以全片平均帧率计算。</p>"
            )
        if case == "pq":
            parts.append("<p>仅验证 10 位 BT.2020 / PQ 标记拦截，未测 HDR 还原。</p>")
        if case == "occluded":
            parts.append(
                '<p><a href="occluded/seek.json">独立进程跳转与顺序解码比对</a>　'
                '<a href="occluded/seek-0-11.png">F11</a> → '
                '<a href="occluded/seek-1-23.png">F23</a> → '
                '<a href="occluded/seek-2-11.png">F11</a></p>'
                "<p>F23 单帧遮挡与全片最大差热图</p>"
                '<img src="occluded/occlusion-23.png" alt="F23 遮挡"> '
                '<img src="occluded/occlusion-map.png" alt="最大差热图">'
            )
        if result["evidence"]:
            parts.append("<details open><summary>故障时间（片内）</summary><pre>")
            for row in result["evidence"]:
                parts.append(
                    f"F{row['frame']}　{row['ms']} ms　{escape(', '.join(row['issues']))}"
                )
            parts.append("</pre></details>")
        parts.append("</article>")
    (output / "index.html").write_text(
        "\n".join(parts) + "</main></html>", encoding="utf8"
    )


def replay(root, output, pin):
    validate(root, pin)
    output.mkdir()
    cases = {}
    score = {
        "manifest_sha256": pin,
        "independent_acceptance": False,
        "cases": cases,
        "engine": {m.__name__: digest(Path(m.__file__)) for m in (local, picture)},
    }
    for case in CASES:
        folder = output / case
        source = root / f"{case}.mov"
        plan = local.read_json(root / f"{case}.json")
        reference = root / "clean.mov" if case == "occluded" else None
        report = local.inspect(source, plan, folder, reference)
        cases[case] = audit(case, root, folder, report)
    validate(root, pin)
    score["matches"] = not any(
        result[key]
        for result in cases.values()
        for key in ("misses", "false_alarms", "failed_checks")
    )
    write(output / "score.json", score)
    index(root, output, score)
    return score


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="逐帧复测已冻结样片，保留误报漏检")
    parser.add_argument("corpus", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--manifest-sha256", required=True)
    args = parser.parse_args()
    result = replay(args.corpus, args.output, args.manifest_sha256)
    print(args.output / "score.json")
    raise SystemExit(0 if result["matches"] else 2)
