"""Offline narration revisions and sample-locked dry previews from existing WAVs."""

import itertools
import json
import re
import sqlite3
import unicodedata
from bisect import bisect_left
from contextlib import closing
from fractions import Fraction

from .advisor.cases_core import digest, integer, items, need, sha, text, token
from .cg_cast_audio import unpack
from .cg_sound import RATE
from .power_review.common import fields, sha256, wave_data


def _label(value):
    s = text(value, 500)
    need(
        s == value
        and not any(c in s for c in ("<", ">", "-->"))
        and not any(unicodedata.category(c) == "Cf" for c in s)
        and any(c.isalnum() for c in s),
        "讲稿含控制符、标签或空白",
    )
    return s


def _event(heads, edit):
    fields(edit, "id actor base locale text spoken file sha256")
    cue = integer(edit["id"], 1, 120)
    token(edit["actor"])
    prior = heads.get(cue)
    need(
        edit["base"] == (prior["revision"] if prior else None),
        f"第 {cue} 句已有新版本，请核对历史再合并",
    )
    need(
        re.fullmatch(
            r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2}|-[0-9]{3})?",
            text(edit["locale"], 16),
        )
        and edit["locale"] == edit["locale"].strip(),
        "请提供规范语言代码，例如 zh-Hans 或 en-US",
    )
    _label(edit["text"])
    _label(edit["spoken"])
    need(token(edit["file"]).lower().endswith(".wav"), "音源只允许目录内 WAV 文件")
    sha(edit["sha256"])
    if prior:
        need(
            any(prior[k] != edit[k] for k in ("text", "spoken", "locale", "sha256")),
            "无实质改动",
        )
        if any(prior[k] != edit[k] for k in ("spoken", "locale")):
            need(prior["sha256"] != edit["sha256"], "口播或语言已变，需补录")
    return {**edit, "revision": digest(edit)}


def journal(path, edits=None):
    """Atomic compare-and-append. Independent cue revisions can advance in parallel."""
    need(not path.is_symlink() and (path.is_file() or edits is not None), "改稿库无效")
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE" if edits is not None else "BEGIN")
        tables = {
            row[0]
            for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        need(
            tables == {"retakes"} or (edits is not None and not tables),
            "请使用独立的旁白改稿库",
        )
        if edits is not None:
            db.execute(
                "CREATE TABLE IF NOT EXISTS retakes (seq INTEGER PRIMARY KEY, revision TEXT UNIQUE, entry TEXT NOT NULL)"
            )
        heads, history = {}, []
        for revision, payload in db.execute(
            "SELECT revision,entry FROM retakes ORDER BY seq"
        ):
            row = _event(heads, json.loads(payload))
            need(row["revision"] == revision, "改稿历史不匹配")
            heads[row["id"]] = row
            history.append(row)
        if edits is not None:
            for edit in items(edits, 120):
                row = _event(heads, edit)
                db.execute(
                    "INSERT INTO retakes(revision,entry) VALUES (?,?)",
                    (row["revision"], json.dumps(edit, ensure_ascii=False)),
                )
                heads[row["id"]] = row
                history.append(row)
        need(
            heads and sorted(heads) == list(range(1, len(heads) + 1)),
            "句号必须从一开始连续",
        )
        return {"lines": [heads[i] for i in sorted(heads)], "history": history}


def _fraction(s):
    need(
        type(s) is str and re.fullmatch(r"[1-9][0-9]{0,8}/[1-9][0-9]{0,8}", s),
        "时基必须为正分数",
    )
    return Fraction(s)


def frame_edges(clock):
    """All timestamps include the exclusive end, referred to the first video PTS."""
    if isinstance(clock, dict) and "fps" in clock:
        fields(clock, "fps frames")
        rate = _fraction(clock["fps"])
        need(1 <= rate <= 120, "帧率超限")
        timestamps = range(integer(clock["frames"], 1, 72000) + 1)
        tick = 1 / rate
    else:
        fields(clock, "time_base pts")
        tick = _fraction(clock["time_base"])
        timestamps = items(clock["pts"], 72001)
        need(len(timestamps) >= 2, "需提供画面起点和独占终点")
        for t in timestamps:
            integer(t, -(10**15), 10**15)
    n, d = tick.numerator * RATE, tick.denominator
    edges = [(2 * (t - timestamps[0]) * n + d) // (2 * d) for t in timestamps]
    need(
        all(y - x >= 48 for x, y in itertools.pairwise(edges))
        and edges[-1] <= 600 * RATE,
        "帧时码倒序、间隔不足一毫秒或超过十分钟",
    )
    return edges


def _fit(edge, start, end, a, b, margin, gap, slack):
    pos = edge[start] + margin + slack
    pair = []
    for n in (a, b):
        first = bisect_left(edge, pos, start, end + 1)
        if first >= end:
            return None
        stop = bisect_left(edge, edge[first] + n, first + 1, end + 1)
        if stop > end or edge[stop] + margin > edge[end]:
            return None
        pair.append(
            {
                "frames": [first, stop],
                "samples": [edge[first], edge[stop]],
                "used": n,
            }
        )
        pos = edge[stop] + gap + slack
    return pair


def schedule(clock, lengths, ends, margin, gap):
    """Fit each pair to measured clip lengths. Never trim or stretch a take."""
    edge = frame_edges(clock)
    integer(margin, 0, 10 * RATE)
    integer(gap, 0, 10 * RATE)
    need(
        len(items(ends, 60)) * 2 == len(lengths) and ends[-1] == len(edge) - 1,
        "每镜两句，末镜须覆盖到片尾",
    )
    windows = []
    start = 0
    for i, end in enumerate(ends):
        integer(end, start + 1, len(edge) - 1)
        a, b = [integer(n, 1, RATE * 30) for n in lengths[2 * i : 2 * i + 2]]

        end_sample = edge[end]
        # Monotone fit search reserves equal extra breathing room at both
        # entrances and at the tail, even for irregular presentation times.
        lo, hi = 0, (end_sample - edge[start]) // 3
        pair = _fit(edge, start, end, a, b, margin, gap, 0)
        need(pair is not None, f"第 {i + 1} 镜超窗，请缩稿或补录")
        while lo < hi:
            m = (lo + hi + 1) // 2
            trial = _fit(edge, start, end, a, b, margin, gap, m)
            if trial and end_sample - trial[-1]["samples"][1] >= margin + m:
                lo = m
                pair = trial
            else:
                hi = m - 1
        windows.extend(pair)
        start = end
    return windows, edge[-1]


def _old(raw):
    s = raw.decode("utf-8-sig").replace("\r\n", "\n").strip()
    is_vtt = s.startswith("WEBVTT\n\n")
    s = s.removeprefix("WEBVTT\n\n")
    pattern = r"(\d{2,3}):([0-5]\d):([0-5]\d)" + (r"\." if is_vtt else ",") + r"(\d{3})"

    def sample(t):
        m = re.fullmatch(pattern, t)
        need(m, "旧字幕时码无效")
        h, minutes, seconds, ms = map(int, m.groups())
        return (((h * 60 + minutes) * 60 + seconds) * 1000 + ms) * 48

    rows = []
    for i, block in enumerate(s.split("\n\n"), 1):
        lines = block.splitlines()
        if is_vtt and lines and " --> " in lines[0]:
            lines.insert(0, str(i))
        need(len(lines) >= 3 and lines[0] == str(i), "旧字幕编号或格式不支持")
        times = lines[1].split(" --> ")
        need(len(times) == 2, "旧字幕缺少时码")
        a, b = map(sample, times)
        need(
            (not rows or rows[-1]["samples"][1] <= a) and a < b, "旧字幕时窗重叠或倒序"
        )
        rows.append({"samples": [a, b], "text": _label(" ".join(lines[2:]))})
    return rows


def _subs(rows, vtt=False):
    def stamp(sample):
        ms = (sample + 24) // 48
        sep = "." if vtt else ","
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02}{sep}{ms % 1000:03}"

    blocks = ["WEBVTT"] if vtt else []
    for r in rows:
        a, b = map(stamp, r["samples"])
        blocks.append(f"{r['id']}\n{a} --> {b}\n{r['text']}")
    return ("\n\n".join(blocks) + "\n").encode()


def preview(lines, folder, layout, old=None, review=None):
    """Return an immutable proposal and optional new dry track. No provider calls."""
    fields(layout, "clock ends margin gap")
    need(not folder.is_symlink() and folder.is_dir(), "干声目录无效")
    clips = []
    used = 0
    for i, line in enumerate(items(lines, 120), 1):
        need(integer(line["id"]) == i, "句号不连续")
        need(
            digest({k: v for k, v in line.items() if k != "revision"})
            == line["revision"],
            "改稿摘要不匹配",
        )
        file = folder / token(line["file"])
        need(
            file.is_file()
            and not file.is_symlink()
            and file.stat().st_size <= 30 * 2 * RATE + 65536,
            "音源缺失或超限",
        )
        data = file.read_bytes()
        need(sha256(data) == line["sha256"], "旧句源文件已变化")
        hz, ch, raw = unpack(data)
        need((hz, ch) == (RATE, 1) and any(raw), "预览需非静音 48 kHz 单声道干声")
        used += len(raw) // 2
        need(used <= 600 * RATE, "累计声音长度超出十分钟")
        clips.append(raw)
    windows, total = schedule(lengths=[len(c) // 2 for c in clips], **layout)
    prior = _old(old) if old is not None else None
    need(prior is None or len(prior) == len(lines), "旧稿数量不同，需人工重新配对")
    rows = []
    for i, (line, w) in enumerate(zip(lines, windows, strict=True)):
        row = {**line, **w}
        if prior:
            before = prior[i]
            row["old"] = before
            row["text_changed"] = before["text"] != line["text"]
            row["delta_samples"] = [
                new - past
                for new, past in zip(w["samples"], before["samples"], strict=True)
            ]
        rows.append(row)
    proposal = {
        "layout_sha256": digest(layout),
        "samples": total,
        "rows": rows,
        "old_sha256": sha256(old) if prior else None,
    }
    revision = digest(proposal)
    report = {
        **proposal,
        "proposal": revision,
        "orders": 0,
        "signed_off": False,
        "commercial_clearance": False,
    }
    if prior and review is None:
        return {**report, "state": "review_required"}, {}
    if review is not None:
        fields(review, "proposal reviewer retime")
        need(prior and review["proposal"] == revision, "旧时窗或提案已变化")
        token(review["reviewer"])
        ids = [integer(i, 1, len(rows)) for i in items(review["retime"], 120)]
        need(ids == list(range(1, len(rows) + 1)), "仍有旧句未确认重排，保留原工程")
        report["review"] = review
    audio = bytearray(2 * total)
    for clip, row in zip(clips, rows, strict=True):
        pos = row["samples"][0] * 2
        audio[pos : pos + len(clip)] = clip
    files = {
        "preview.wav": wave_data(audio, RATE),
        "preview.srt": _subs(rows),
        "preview.vtt": _subs(rows, True),
    }
    return {
        **report,
        "state": "preview",
        "files": {k: sha256(v) for k, v in files.items()},
    }, files
