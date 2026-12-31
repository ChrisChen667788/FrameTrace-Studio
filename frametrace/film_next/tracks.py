"""60. Plan independent music references against an immutable dialogue track.

Only supplied dialogue can be returned. This planner never loads or creates music.
"""

from fractions import Fraction
from json import dumps

from ..advisor.datafilm import (
    boolean,
    check,
    checksum,
    choice,
    code,
    digest,
    film_storyboard,
    index,
    integer,
    rows,
    text,
)
from ..power_review.common import artifact, binary, fields, pcm, sha256


def _preroll(spec):
    # Get labels and checked evidence identifiers from the original storyboard. Its 60 s
    # shot limit is applied below after chapter splitting, not against the full programme.
    total = integer(spec["seconds"], 1, 1800) * 24
    topics = index(spec["topics"], lo=3, hi=5)
    minimum = 96 + 48 * len(topics)
    check(total >= minimum, "每段至少两秒")
    template = film_storyboard({**spec, "seconds": minimum // 24})
    weights = []
    for item in topics.values():
        n = integer(item["weight"], 1, 100)
        weights.append(n * integer(item["characters"], 1, 20000))
    extra = total - minimum
    shares = [Fraction(extra * w, sum(weights)) for w in weights]
    lengths = [48 + int(x) for x in shares]
    for i in sorted(range(len(shares)), key=lambda i: -(shares[i] % 1))[
        : total - 96 - sum(lengths)
    ]:
        lengths[i] += 1
    return template["n045"], list(
        zip(template["cuts"], [48, *lengths, 48], strict=True)
    )


def _chapters(timeline, profile):
    fields(profile, "id max_frames required")
    limit = integer(profile["max_frames"], 48, 1440)
    needed = {code(k) for k in rows(profile["required"], 0, 24)}
    result = []
    cursor = 0
    for cut, length in timeline:
        count = (length + limit - 1) // limit
        for part in range(count):
            n = length // count + int(part < length % count)
            result.append(
                {
                    **cut,
                    "id": f"C{len(result) + 1:03}",
                    "parent": cut["id"],
                    "part": part + 1,
                    "start": cursor,
                    "end": cursor + n,
                    "frames": n,
                }
            )
            cursor += n
    return {"cuts": result, "requires": sorted(needed), "frames": cursor}


def _beats(track, total, voices):
    fields(track, "sha256 origin bpm offset_frame duck_db grant")
    origin = choice(track["origin"], ("licensed-stems", "local", "api-receipt"))
    source = checksum(track["sha256"])
    grant = fields(track["grant"], "holder sha256 film track stems")
    ok = all(
        [
            source == grant["sha256"],
            boolean(grant["film"]),
            boolean(grant["track"]),
            boolean(grant["stems"]) or origin != "licensed-stems",
            bool(code(grant["holder"])),
        ]
    )
    if not ok:
        return None
    step = Fraction(60 * 24, integer(track["bpm"], 20, 320))
    beat = integer(track["offset_frame"], 0, total - 1)
    beats = []
    while round(beat) < total:
        beats.append(round(beat))
        beat += step
    drop = integer(track["duck_db"], 0, 48)
    gain = []
    for a, b in voices:
        if gain and gain[-1][0] == a:
            gain.pop()
        else:
            gain.append([a, -drop])
        gain.append([b, 0])
    return {
        "source": source,
        "origin": origin,
        "grant_digest": digest(grant),
        "beat_frames": beats,
        "gain_db": gain,
    }


DIALOGUE_LIMIT = 18_000_000


def storyboard(d):
    fields(d, "spec goal audience profiles selected available dialogue music required")
    spec = fields(d["spec"], "brand closing seconds topics")
    check(
        len({code(t["evidence"]) for t in spec["topics"]}) == len(spec["topics"]),
        "每章需独立证据",
    )
    brief, timeline = _preroll(spec)
    brief.update(
        goal=text(d["goal"]), audience=text(d["audience"]), target=spec["seconds"]
    )
    profiles = index(d["profiles"], hi=8)
    total = spec["seconds"] * 24
    active = choice(d["selected"], profiles)
    dialogue = fields(d["dialogue"], "sha256 ranges", "wav")
    voice = checksum(dialogue["sha256"])
    spans = []
    previous = 0
    for span in rows(dialogue["ranges"], 0, 500):
        a, b = rows(span, 2, 2)
        integer(a, previous, total - 1)
        previous = integer(b, a + 1, total)
        spans.append([a, b])
    issues = []
    track = d["music"]
    score = _beats(track, total, spans) if track is not None else None
    if track is not None and score is None:
        issues.append("配乐或成片授权不符，隔离音乐")
    if boolean(d["required"]) and score is None:
        issues.append("合同要求配乐，净声仅可内部复核")
    options = {}
    available = {code(k) for k in rows(d["available"], 0, 128)}
    for key, profile in profiles.items():
        layout = _chapters(timeline, profile)
        needs = set(layout.pop("requires"))
        layout["missing"] = sorted(needs - available)
        options[key] = layout
    if options[active]["missing"]:
        issues.append("当前交付规格有缺件")
    plan = {
        "profile": active,
        "fps": 24,
        "frames": total,
        "dialogue": voice,
        "music": score,
        "cuts": options[active]["cuts"],
    }
    outputs = []
    voice_report = None
    if "wav" in dialogue:
        raw = binary(dialogue["wav"], DIALOGUE_LIMIT)
        samples, hz = pcm(dialogue["wav"], limit=DIALOGUE_LIMIT)
        check(voice == sha256(raw), "对白底轨已改变")
        check(len(samples) * 24 == 2 * total * hz, "原声与目标帧数不同")
        voice_report = {
            "pcm_sha256": sha256(samples),
            "sample_rate": hz,
            "samples": len(samples) // 2,
        }
        if not issues:
            outputs.append(artifact("dialogue.wav", "audio/wav", raw))
    if not issues:
        outputs.append(
            artifact(
                "timeline.json", "application/json", dumps(plan, ensure_ascii=False)
            )
        )
    return {
        "options": options,
        "n045": brief,
        "issues": issues,
        "plan": plan,
        "dialogue_check": voice_report,
        "artifacts": outputs,
        "scope": "帧区间左闭右开。音乐只登记授权引用、节拍和增益，不合成或请求音源。对白可选核验单声道 PCM16。合同、术语识别和正式交付另审。",
    }
