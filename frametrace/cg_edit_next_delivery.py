"""Local cut-list interchange, cue reassembly and frame-record conform.

A camera log is a planned source, never evidence of rendered pixels.
"""

import csv
import html
import io
import json
from bisect import bisect_right
from math import ceil, floor, isfinite

from .advisor.cases_core import integer, items, need, sha, text, token
from .cg_cast_audio import unpack
from .cg_edit_next import (
    Index,
    edit,
    handles,
    ledger,
    rate,
    rational,
    signature,
    step,
    tc,
)
from .cg_edit_next_mix import captions, chunks, cue_map, diff, expand, sample, stamp
from .power_review.common import fields, sha256, wave_data


def edl(p):
    row = ledger(p)["V1"]
    need(len(row) <= 999, "单卷 EDL 最多 999 条事件")
    fps = p["fps"]
    mode = "DROP FRAME" if ";" in tc(0, fps) else "NON-DROP FRAME"
    lines = ["TITLE: FRAMETRACE V1 OFFLINE", f"FCM: {mode}", ""]
    reels = {k: f"R{i:07d}" for i, k in enumerate(sorted(p["assets"]), 1)}
    for i, c in enumerate(row, 1):
        src = rational(c["src"])
        need(
            src.denominator == 1
            and step(p, c) == 1
            and rate(p["assets"][c["asset"]]["fps"]) == rate(fps),
            "变速、混帧或子帧请先转制",
        )
        start = c["start"]
        stop = c["stop"]
        times = " ".join(
            tc(t, fps) for t in [int(src), int(src) + stop - start, start, stop]
        )
        lines.extend(
            [
                f"{i:03d}  {reels[c['asset']]} V     C        {times}",
                f"* FROM CLIP NAME: {c['asset']}",
                "",
            ]
        )
    return "\n".join(lines)


def sheet(p):
    rows = ledger(p)
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "id",
            "track",
            "asset",
            "start",
            "stop",
            "src",
            "step",
            "label",
            "group",
            "source_sha256",
        ]
    )
    for track in sorted(rows):
        for c in rows[track]:
            row = [
                c["id"],
                track,
                c["asset"],
                c["start"],
                c["stop"],
                str(rational(c["src"])),
                str(step(p, c)),
                c.get("label", ""),
                c.get("group", ""),
                p["assets"][c["asset"]]["sha256"],
            ]
            writer.writerow(
                [
                    "'" + x
                    if isinstance(x, str)
                    and x.lstrip().startswith(("=", "+", "-", "@"))
                    else x
                    for x in row
                ]
            )
    return output.getvalue()


def stem(p, voices):
    ledger(p)
    limit = max(c["stop"] for c in p["clips"])
    length = sample(limit, p["fps"])
    need(length <= 600 * 48000, "音轨导出需按 10 分钟内分卷")
    windows = cue_map(p)
    pcm = bytearray(length * 2)
    cache = {}
    for c in ledger(p)["A1"]:
        asset = c["asset"]
        if asset not in cache:
            raw = voices[asset]
            need(sha256(raw) == p["assets"][asset]["sha256"], "音源不符")
            hz, channels, data = unpack(raw)
            need((hz, channels) == (48000, 1), "需要 48k 单声道")
            cache[asset] = data + bytes(2 * p["assets"][asset].get("silent_tail", 0))
        a, b, src = windows[c["id"]]
        data = cache[asset][2 * src : 2 * (src + b - a)]
        need(len(data) == 2 * (b - a), "重排后缺样点，请人工修剪")
        pcm[2 * a : 2 * b] = data
    return wave_data(pcm, 48000)


def inventory(files, roles):
    need(
        files and set(files) == set(roles) and "manifest.json" not in files, "清单不全"
    )
    need(len({k.casefold() for k in files}) == len(files), "文件重名")
    return {
        token(name): {
            "size": len(raw),
            "role": token(roles[name]),
            "sha256": sha256(raw),
        }
        for name, raw in files.items()
    }


def review(p):
    out = [
        '<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>镜证 · 剪辑单</title><style>body{font:16px/1.6 system-ui;color:#edeff2;background:#151820;margin:3vw auto;max-width:62em}article{border-top:1px solid #495467;padding:10px}a{color:#79e0d2;margin-right:12px}small{color:#b1bfd9}</style><h1>离线剪辑单</h1><p>仅为帧表与文本对照，未签收。区间左闭右开。</p>'
    ]
    rows = ledger(p)["V1"]
    index = Index(p)
    for c in rows:
        out.append(f'<a href="#{c["id"]}">{c["id"]}</a>')
    for c in rows:
        lo, hi = c["start"], c["stop"]
        out.append(
            f'<article id="{c["id"]}"><h2>{html.escape(c.get("label", c["id"]))}</h2><small>{stamp(lo, p["fps"], True)} – {stamp(hi, p["fps"], True)} · [{lo}, {hi})</small>'
        )
        if "T1" in index.tracks:
            for x in index.span("T1", lo, hi):
                out.append(f"<p>{x['start']} · {html.escape(x['label'])}</p>")
        out.append("</article>")
    return "".join(out) + "</html>"


def chapters(p):
    lines = ["WEBVTT", ""]
    for c in ledger(p)["V1"]:
        start = stamp(c["start"], p["fps"], True)
        stop = stamp(c["stop"], p["fps"], True)
        lines.extend([f"{start} --> {stop}", html.escape(c.get("label", c["id"])), ""])
    return "\n".join(lines)


def relink(p, media):
    """Match by bytes, preserving ambiguous candidates for explicit choice."""
    ledger(p)
    hashes = {}
    for name, raw in media.items():
        hashes.setdefault(sha256(raw), []).append(token(name))
    return {k: sorted(hashes.get(m["sha256"], [])) for k, m in p["assets"].items()}


def reopen(files, manifest, expected):
    need(signature(manifest) == sha(expected), "清单被替换")
    need(
        inventory(files, {k: m["role"] for k, m in manifest.items()}) == manifest,
        "交接包发生变化",
    )
    need(manifest["timeline.json"]["role"] == "timeline", "角色错误")
    p = json.loads(files["timeline.json"])
    ledger(p)
    return p


def production(camera, metadata, voices, original):
    """Conform a 1-based sequence of lens records and a 0-based voice edit."""
    frames = items(json.loads(camera), 300000)
    fps = metadata["fps"]
    need(
        metadata["rate"] == 48000 and metadata["length"] == sample(len(frames), fps),
        "帧表与声音长度不同",
    )
    p = {
        "assets": {
            "camera": {"frames": len(frames), "sha256": sha256(camera), "fps": fps}
        },
        "fps": fps,
        "clips": [],
        "locks": [],
    }
    shots = []
    for i, f in enumerate(frames):
        need(integer(f["frame"]) == i + 1, "机位帧表缺帧")
        view = token(f["view"])
        for field in ("lens", "distance"):
            x = f[field]
            need(type(x) in (int, float) and isfinite(x) and x > 0, "镜头参数异常")
        if not shots or shots[-1]["label"] != view:
            shots.append(
                {
                    "id": f"shot{len(shots) + 1:03d}",
                    "track": "V1",
                    "label": view,
                    "start": i,
                    "stop": i + 1,
                    "src": i,
                    "asset": "camera",
                    "speed": 1,
                }
            )
        shots[-1]["stop"] = i + 1
    for shot in shots:
        shot["group"] = shot["id"]
    p["assets"]["camera"]["views"] = [[shot["stop"], shot["label"]] for shot in shots]
    p["clips"].extend(shots)
    shot_map = Index(p)
    for x in items(metadata["rows"]):
        key = f"{integer(x['id'], 1, 999):02d}"
        a, b = x["frames"]
        integer(b, integer(a) + 1, len(frames))
        left, right = x["source_frames"]
        need(
            integer(x["samples"]) == sample(right, fps) - sample(left, fps),
            "原始句窗样点不匹配",
        )
        raw = voices["voice" + key]
        actual = len(unpack(raw)[2]) // 2
        head, tail = x["trim"]
        need(actual + integer(head) + integer(tail) == x["samples"], "裁剪与实音不一致")
        pad = sample(b, fps) - sample(a, fps) - actual
        need(0 <= pad < 48000 / rate(fps), "补静音必须小于一帧")
        name = f"voice{key}"
        p["assets"][name] = {
            "frames": b - a,
            "fps": fps,
            "sha256": sha(x["audio"]),
            "silent_tail": pad,
        }
        shot = next(shot_map.span("V1", a, b))
        group = shot["group"]
        item = {
            "start": a,
            "stop": b,
            "asset": name,
            "src": 0,
            "speed": 1,
            "group": group,
        }
        p["clips"].extend(
            [
                dict(item, id="A" + key, track="A1"),
                dict(item, id="T" + key, track="T1", label=text(x["text"], 1000)),
            ]
        )
    need(
        sha256(original) == metadata["audio"]
        and unpack(original, stem=True)[2] == unpack(stem(p, voices), stem=True)[2],
        "原轨与重组 PCM 不一致",
    )
    return p


def view_conflicts(p, clips):
    """Source shot labels are tied to physical camera cuts, even after a roll."""
    out = []
    boundaries = {
        k: [v[0] for v in asset["views"]]
        for k, asset in p["assets"].items()
        if "views" in asset
    }
    for c in clips:
        k = c["asset"]
        if k not in boundaries or "label" not in c:
            continue
        ends = boundaries[k]
        start = c["start"]
        length = c["stop"] - start
        x = rational(c["src"])
        v = step(p, c)
        last = x + (length - 1) * v
        for i in range(
            bisect_right(ends, min(x, last)), bisect_right(ends, max(x, last)) + 1
        ):
            actual = p["assets"][k]["views"][i][1]
            if actual == c["label"]:
                continue
            lo, hi = ends[i - 1] if i else 0, ends[i]
            if v > 0:
                a, b = ceil((lo - x) / v), ceil((hi - x) / v)
            elif v < 0:
                a, b = floor((hi - x) / v) + 1, floor((lo - x) / v) + 1
            else:
                a, b = 0, length
            a, b = max(0, a), min(length, b)
            if b > a:
                out.append(
                    {
                        "clip": c["id"],
                        "range": [start + a, start + b],
                        "expected": c["label"],
                        "actual": actual,
                    }
                )
                need(len(out) <= 100000, "机位冲突过多，请按段复核")
    return out


def bundle(before, recipe, voices=None):
    fields(recipe, "base operations", "transitions")
    need(recipe["base"] == signature(before), "编辑版本失效")
    items(recipe["operations"], 128, True)
    p = (
        edit(before, recipe["operations"], recipe["base"])
        if recipe["operations"]
        else before
    )
    rows = ledger(p)
    need("V1" in rows, "交付缺主视频轨")
    last = max(c["stop"] for c in p["clips"])
    changes = diff(before, p)
    end = max([last] + [c["stop"] for c in before["clips"]])
    runs = expand(
        [span for k, v in changes.items() if k.startswith("V") for span in v],
        end,
        recipe.get("transitions", []),
    )
    runs = [[a, min(b, last)] for a, b in runs if a < last]
    cuts = sorted(
        {
            edge
            for c in rows["V1"]
            for edge in (c["start"], c["stop"])
            if 0 < edge < last
        }
    )
    jobs = chunks(runs, cuts, last, 120, 2)
    summary = {
        "signed_off": False,
        "scope": "editorial only",
        "revision": signature(p),
        "changed": changes,
        "gaps": Index(p).gaps("V1", 0, last),
        "dirty_frames": sum(b - a for a, b in runs),
        "jobs": jobs,
        "source_view_conflicts": view_conflicts(p, rows["V1"]),
        "handles": {c["id"]: handles(p, c) for c in rows["V1"]},
    }
    if "A1" in rows:
        summary["samples"] = cue_map(p)
        coverage = Index(p)
        summary["cross_shot_dialogue"] = [
            c["id"]
            for c in rows["A1"]
            if c.get("group")
            and not any(
                x.get("group") == c["group"]
                and x["start"] <= c["start"]
                and c["stop"] <= x["stop"]
                for x in coverage.span("V1", c["start"], c["stop"])
            )
        ]
        summary["silent_tail_samples"] = {
            k: v["silent_tail"] for k, v in p["assets"].items() if v.get("silent_tail")
        }
        summary["voice_caption_mismatch"] = sorted(
            {
                (c.get("group"), c["start"], c["stop"], c["asset"])
                for c in rows.get("T1", [])
            }
            ^ {(c.get("group"), c["start"], c["stop"], c["asset"]) for c in rows["A1"]},
            key=str,
        )
    files = {}
    roles = {}

    def add(name, data, role):
        files[name] = data.encode() if isinstance(data, str) else data
        roles[name] = role

    add("timeline.json", json.dumps(p, ensure_ascii=False), "timeline")
    add("sheet.csv", sheet(p), "cuts")
    add("chapters.vtt", chapters(p), "chapters")
    add("review.html", review(p), "review")
    try:
        add("V1.edl", edl(p), "offline-edl")
    except ValueError as exc:
        summary["edl_unavailable"] = str(exc)
    if "T1" in rows:
        add("subtitles.vtt", captions(p), "web-subtitles")
        add("subtitles.srt", captions(p, vtt=False), "subtitles")
    if voices is not None and "A1" in rows:
        add("voice.wav", stem(p, voices), "voice")
    add("report.json", json.dumps(summary, ensure_ascii=False), "report")
    manifest = inventory(files, roles)
    reopen(files, manifest, signature(manifest))
    return files, manifest
