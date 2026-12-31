"""A controlled counterflow teaching model. Render only from typed facts."""

from PIL import Image, ImageDraw

from ..advisor import cases_power as legacy
from ..advisor.cases_core import (
    amount,
    codes,
    decimal,
    digest,
    enum,
    need,
    rows,
    sha,
    token,
)
from .common import artifact, binary, fields, pcm, png, sha256
from .energy import read_numbers


def _values(model):
    fields(model, "heat_kw cold_in_c hot_in_c cold_kw_k hot_kw_k steady")
    need(model["steady"] is True, "仅支持稳态、无热损定热量教学边界")
    q, cold, hot, cc, ch = [
        amount(model[k])
        for k in ("heat_kw", "cold_in_c", "hot_in_c", "cold_kw_k", "hot_kw_k")
    ]
    need(min(q, cc, ch) > 0, "换热量和热容流率必须为正")
    co = cold + q / cc
    ho = hot - q / ch
    need(co < hot and cold < ho, "逆流两端温差须为正")
    return cold, co, hot, ho


def _curve(values):
    cold, co, hot, ho = values
    image = Image.new("RGB", (720, 326), "#12252e")
    draw = ImageDraw.Draw(image)
    for t in range(5):
        y = 68 + 50 * t
        draw.line(((56, y), (660, y)), fill="#2a424c", width=1)

    def pos(v):
        return 258 - 174 * float((v - cold) / (hot - cold))

    for a, b, color in ((hot, ho, "#fda465"), (co, cold, "#6de0ee")):
        draw.line(((62, pos(a)), (651, pos(b))), fill=color, width=5)
        for v, x in ((a, 62), (b, 651)):
            y = pos(v)
            draw.ellipse((x - 6, y - 6, x + 6, y + 6), fill=color)
    draw.text(
        (29, 17),
        "HOT   " + decimal(hot) + " -> " + decimal(ho) + " C",
        fill="#fda465",
        font_size=22,
    )
    draw.text(
        (29, 286),
        "COLD   " + decimal(cold) + " -> " + decimal(co) + " C",
        fill="#6de0ee",
        font_size=22,
    )
    return png(image)


def _caption(cold, co):
    reading = decimal(co)
    line = f"冷侧从 {decimal(cold)}°C 升至 {reading}°C。"
    return {
        "curve": {"cold_out_c": reading},
        "subtitle": line,
        "script": line,
        "spoken": read_numbers(line),
        "quiz": {"question": "冷侧出口为多少摄氏度？", "answer": reading + "°C"},
    }


def heat(d):
    fields(
        d,
        "project source next_cold_kw_k action locked courses",
        "before_audio next_audio",
    )
    project = token(d["project"])
    source = d["source"]
    prev = _values(source)
    updated = {**source, "cold_kw_k": d["next_cold_kw_k"]}
    next_values = _values(updated)
    mode = enum(d["action"], ("preview", "apply", "restore"))
    need(prev != next_values, "更新量须改变出口温度")
    objects = {
        "flow": [],
        "formula": ["flow"],
        "S2.frame": ["formula"],
        "S2.script": ["formula"],
        "S2.voice": ["S2.script"],
        "S2.caption": ["S2.script"],
        "S2.quiz": ["formula"],
        "S1.frame": [],
        "S1.voice": [],
    }
    locked = set(codes(d["locked"], empty=True))
    need(locked <= objects.keys(), "锁定对象不在当前工程")
    graph = [
        {"id": k, "parents": v, "locked": k in locked, "layer": k.split(".")[-1]}
        for k, v in objects.items()
    ]
    outline = legacy.fanout({"changed": ["flow"], "nodes": graph})
    old = _caption(*prev[:2])
    new = _caption(*next_values[:2])
    courses = rows(d["courses"])
    for c in courses.values():
        fields(c, "id adopt original")
        need(
            type(c["adopt"]) is bool and sha(c["original"]) == digest(source),
            "课程版本冲突，保留原稿",
        )
    out = {
        "impact": outline["order"],
        "state": "review" if outline["ok"] else "blocked",
        "issues": [] if outline["ok"] else ["变更与锁定冲突"],
        "course_decisions": {
            k: "restore" if mode == "restore" else ("update" if r["adopt"] else "keep")
            for k, r in courses.items()
        },
        "source_id": digest(source),
        "proposed_id": digest(updated),
        "proposed_claims": new,
        "review_required": ["S2.voice", "S2.quiz", "S2.frame"],
        "artifacts": [],
    }
    if mode == "preview" or not outline["ok"]:
        return out
    audio = {}
    for label, statement in (
        ("before_audio", "介绍换热器入口与流向。"),
        ("next_audio", new["spoken"]),
    ):
        if label in d:
            ref = fields(d[label], "wave license spoken_sha256")
            need(sha(ref["spoken_sha256"]) == digest(statement), "录音与口播稿摘要不符")
            raw, rate = pcm(ref["wave"])
            need(any(raw), "静音不能作为已审录音")
            audio[label] = {
                "sha": sha256(raw),
                "rate": rate,
                "license": token(ref["license"]),
            }
    # Shot 1 is an immutable input illustration. Its bytes and source audio are
    # independently addressed. A missing audio source never receives a pass.
    s1 = Image.new("RGB", (720, 326), "#12252e")
    pen = ImageDraw.Draw(s1)
    for y, color, start, end in ((92, "#fda465", 70, 650), (228, "#6de0ee", 650, 70)):
        pen.line(((start, y), (end, y)), fill=color, width=7)
        delta = 18 if start < end else -18
        pen.polygon(
            [(end, y), (end - delta, y - 13), (end - delta, y + 13)], fill=color
        )
    pen.text(
        (70, 133),
        f"INLET   {decimal(prev[0])} / {decimal(prev[2])} C",
        font_size=34,
        fill="white",
    )
    first = png(s1)
    first_key = sha256(first)
    first_audio = audio.get("before_audio")
    raw_frames = [first, _curve(prev), _curve(next_values)]
    out["artifacts"] = [
        artifact(f"{label}.png", "image/png", raw)
        for label, raw in zip(("S1", "S2-before", "S2-after"), raw_frames, strict=True)
        if label != "S2-after" or mode != "restore"
    ]
    for key in audio:
        if (
            key == "before_audio"
            or mode == "apply"
            and any(c["adopt"] for c in courses.values())
        ):
            out["artifacts"].append(
                artifact(key + ".wav", "audio/wav", binary(d[key]["wave"]))
            )
    out["courses"] = {}
    for key, c in courses.items():
        adopt = mode == "apply" and c["adopt"]
        claims = new if adopt else old
        kind = "S2-after" if adopt else "S2-before"
        voice = audio.get("next_audio") if adopt else None
        out["courses"][key] = {
            "id": project + "/" + key,
            "revision": digest(updated if adopt else source),
            "first": {"frame_sha256": first_key, "audio": first_audio},
            "second": {
                **claims,
                "frame": kind + ".png",
                "frame_sha256": sha256(raw_frames[2 if adopt else 1]),
                "voice": voice,
                "needs_recording": voice is None,
            },
            "recheck_approvals": adopt,
        }
    if mode == "restore":
        out.pop("proposed_claims")
        out.pop("proposed_id")
    return out
