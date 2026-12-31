"""Per-utterance provenance over local user-selected files. No biometric inference."""

from datetime import date
from math import ceil

from ..advisor.cases_core import (
    boolean,
    codes,
    digest,
    integer,
    items,
    need,
    ratio,
    rows,
    sha,
    text,
    token,
)
from ..power_review.common import artifact, binary, fields, pcm, sha256, wave_data

RATE = 48000


def samples(w):
    signal, rate = pcm(w)
    need(rate == RATE and any(signal), "需要非静音 48 kHz PCM16 单声道 WAV")
    return signal


def license_check(d):
    fields(d, "site use as_of grants takes")
    site, scope = token(d["site"]), token(d["use"])
    day = date.fromisoformat(text(d["as_of"], 10))
    grants = rows(d["grants"])
    for g in grants.values():
        fields(g, "id speaker owner sites uses start until revoked evidence")
        token(g["speaker"])
        token(g["owner"])
        need(
            site in codes(g["sites"]) and scope in codes(g["uses"]),
            "许可不含指定项目或用途",
        )
        need(
            not boolean(g["revoked"])
            and date.fromisoformat(text(g["start"], 10))
            <= day
            <= date.fromisoformat(text(g["until"], 10)),
            "授权已撤回或不在有效期",
        )
        sha(g["evidence"])
    out = {}
    for k, t in rows(d["takes"]).items():
        fields(t, "id grant speaker batch line script_hash wave file_hash")
        g = grants[token(t["grant"])]
        need(g["speaker"] == token(t["speaker"]), "讲者与授权主体不一致")
        need(sha256(binary(t["wave"])) == sha(t["file_hash"]), "录音文件已变更")
        raw = samples(t["wave"])
        out[k] = {
            "line": token(t["line"]),
            "speaker": t["speaker"],
            "batch": token(t["batch"]),
            "pcm": sha256(raw),
            "file": t["file_hash"],
            "samples": len(raw) // 2,
            "grant": g["id"],
            "grant_revision": digest(g),
            "script_hash": sha(t["script_hash"]),
        }
    return {
        "scope": [site, scope],
        "as_of": day.isoformat(),
        "takes": out,
        "identity_verified": False,
        "warning": "仅核对本次提交的许可声明、匿名讲者代码与录音文件。授权原件和权利人仍需另行核实。",
    }


def inspect(d, listen=False):
    fields(d, "assets cues", "selection")
    proofs = license_check(d["assets"])
    takes = {x["id"]: x for x in d["assets"]["takes"]}
    report = []
    last = 0
    original = bytearray()
    edited = bytearray()
    seen = set()
    for k, c in rows(items(d["cues"], 128)).items():
        fields(c, "id line start end original candidates choose")
        start, end = integer(c["start"], last), integer(c["end"], 1, 1_500_000)
        need(start < end, "句窗重叠或为空")
        ids = [token(c["original"]), *codes(c["candidates"], empty=True)]
        need(
            len(set(ids)) == len(ids) and token(c["choose"]) in ids,
            "原声与候选重复或本句无此版本",
        )
        for i in ids:
            t = proofs["takes"][i]
            need(
                k == t["line"] and digest(text(c["line"], 500)) == t["script_hash"],
                "候选句键或讲稿有变",
            )
            seen.add(i)
        for dest, i in ((original, c["original"]), (edited, c["choose"])):
            raw = samples(takes[i]["wave"])
            need(len(raw) <= 2 * (end - start), "补录超窗，请先比较延长与重录")
            dest.extend(bytes((start - last) * 2))
            dest.extend(raw)
            dest.extend(bytes(2 * (end - start) - len(raw)))
        last = end
        report.append(
            {
                "id": k,
                "window": [start, end],
                "source": c["original"],
                "take": c["choose"],
                **proofs["takes"][c["choose"]],
                "fallback": c["original"] == c["choose"],
            }
        )
    need(seen == set(takes), "录音未分配到台词")
    files = []
    if listen:
        a, b = items(d["selection"], 2)
        a = integer(a, 0, last - 1)
        b = integer(b, a + 1, last)
        for label, track in (("original", original), ("edited", edited)):
            files.append(
                artifact(
                    label + ".wav", "audio/wav", wave_data(track[2 * a : 2 * b], RATE)
                )
            )
    else:
        need("selection" not in d, "整轨导出请移除选区")
        files.append(artifact("mix.wav", "audio/wav", wave_data(edited, RATE)))
    return {
        "rate": RATE,
        "sample_count": last,
        "manifest": report,
        "mix_hash": sha256(edited),
        "original_hash": sha256(original),
        "warning": proofs["warning"],
        "artifacts": files,
    }


def revoke(d):
    """Propagate across every project in a submitted snapshot, never mutate history."""
    fields(d, "projects speaker effective_at", "replacement")
    old = token(d["speaker"])
    if "replacement" in d:
        need(token(d["replacement"]) != old, "新讲者与原讲者相同")
    when = date.fromisoformat(text(d["effective_at"], 10)).isoformat()
    affected = []
    snapshots = []
    files = set()
    for k, p in rows(d["projects"]).items():
        fields(p, "id uses exports")
        lines = rows(p["uses"])
        impacted = []
        current = []
        for lid, row in lines.items():
            fields(row, "id speaker grant review file")
            token(row["grant"])
            sha(row["file"])
            boolean(row["review"])
            if token(row["speaker"]) == old:
                impacted.append(lid)
                files.add(row["file"])
                current.append({**row, "review": False, "state": "frozen"})
            else:
                current.append(dict(row))
        exports = []
        for x in rows(p["exports"]).values():
            fields(x, "id file depends frozen")
            sha(x["file"])
            deps = set(codes(x["depends"]))
            need(deps <= lines.keys(), "导出项存在未知句键")
            dirty = bool(deps.intersection(impacted))
            if dirty:
                files.add(x["file"])
            exports.append({**x, "frozen": boolean(x["frozen"]) or dirty})
        if impacted:
            affected.append({"project": k, "lines": impacted})
        snapshots.append({"id": k, "uses": current, "exports": exports})
    need(affected, "快照中未找到对应讲者")
    # An exported mix may itself be imported as a source by another project.
    # Follow byte identities through the graph before marking anything final.
    dependents = {}
    for p in snapshots:
        index = {line["id"]: line["file"] for line in p["uses"]}
        for x in p["exports"]:
            for key in x["depends"]:
                dependents.setdefault(index[key], set()).add(x["file"])
    queue = list(files)
    while queue:
        for child in dependents.get(queue.pop(), ()):
            if child not in files:
                files.add(child)
                queue.append(child)
    affected = []
    for p in snapshots:
        frozen = []
        for row in p["uses"]:
            if row["file"] in files:
                row.update(review=False, state="frozen")
                frozen.append(row["id"])
        if frozen:
            affected.append({"project": p["id"], "lines": frozen})
        for x in p["exports"]:
            if x["file"] in files:
                x["frozen"] = True
    return {
        "revoked": old,
        "effective_at": when,
        "replacement_pending": d.get("replacement"),
        "blocked_files": sorted(files),
        "affected": affected,
        "before": digest(d["projects"]),
        "projects": snapshots,
        "state": "blocked",
        "issues": ["冻结命中项，需企业落库及新录音复核"],
    }


def alternatives(d):
    fields(d, "fps frames handles assets original pickup retake next_start line")
    fps = ratio(d["fps"])
    need(1 <= fps <= 240, "不支持该帧率")
    frames = integer(d["frames"], 1)
    start = integer(d["next_start"], frames)
    handles = integer(d["handles"])
    rights = license_check(d["assets"])["takes"]
    clips = rows(d["assets"]["takes"])
    a, b, c = [token(d[k]) for k in ("original", "pickup", "retake")]
    need(
        set(rights) == {a, b, c}
        and len(rights) == 3
        and len({t["line"] for t in rights.values()}) == 1
        and all(
            t["script_hash"] == digest(text(d["line"], 500)) for t in rights.values()
        ),
        "提供同一句的原声、超窗补录和重录",
    )
    sizes = {k: ceil(x["samples"] * fps / RATE) for k, x in rights.items()}
    extra = sizes[b] - frames
    need(
        sizes[a] <= frames and sizes[c] <= frames and extra > 0,
        "原声和重录必须在句窗内，补录必须超窗",
    )
    choices = []
    files = []
    for name, i, delta in (("hold", b, extra), ("extend", b, extra), ("retake", c, 0)):
        enabled = name != "extend" or delta <= handles
        choices.append(
            {
                "mode": name,
                "enabled": enabled,
                "take": i,
                "audio_frames": sizes[i],
                "new_duration": frames + delta,
                "consume_handles": delta if name == "extend" else 0,
                "freeze_last": delta if name == "hold" else 0,
                "next_at": max(frames + delta, start),
                "shift": max(0, frames + delta - start),
            }
        )
        if enabled:
            files.append(artifact(name + ".wav", "audio/wav", binary(clips[i]["wave"])))
    return {
        "options": choices,
        "artifacts": files,
        "issues": [] if extra <= handles else ["延镜余量不足"],
        "warning": "停留和延镜共享同一补录，不生成视频。",
    }
