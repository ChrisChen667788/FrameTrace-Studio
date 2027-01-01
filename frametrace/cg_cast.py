"""Offline four-way voice casting. Requests are drafts. No API or model is invoked."""

import base64
import re
import secrets
from copy import deepcopy
from datetime import date

from .advisor.cases_core import boolean, digest, enum, integer, need, sha, text, token
from .cg_cast_audio import frame_window, standardize
from .cg_cast_similarity import screen
from .cg_sound import asr_review
from .power_review.common import fields, sha256
from .voice_checks import license_check, score, terms

ROUTES = ("moss_api", "moss_local", "minimax", "jimeng")
LOCAL = {
    "bf16": ("MOSS-TTS-Local-Transformer-v1.5-bf16", "MOSS-Audio-Tokenizer-v2-bf16"),
    "delay8b": ("MOSS-TTS-v1.5-MLX-8bit", "MOSS-Audio-Tokenizer"),
}
API_MODEL = "OpenMOSS-Team/MOSS-TTS-v1.5"


def descriptor(route, options, spoken):
    model = text(options["model"], 96)
    voice = token(options["voice"])
    if route == "moss_api":
        need(
            model == API_MODEL and voice == "default",
            "须明确适配 MOSS v1.5 默认无参考音色服务",
        )
        return {
            "mode": "vllm-omni-draft",
            "path": "/v1/audio/speech",
            "payload": {
                "model": model,
                "input": spoken,
                "voice": voice,
                "response_format": "wav",
            },
        }
    if route == "moss_local":
        profile = enum(model, LOCAL)
        need(voice == "default", "离线版仅支持已许可的默认音色，不使用参考声音")
        return {
            "mode": "offline-draft",
            "argv": ["moss", "--model", profile, "--file", "spoken.txt"],
            "requires": list(LOCAL[profile]),
        }
    if route == "minimax":
        need(
            re.fullmatch(r"speech-(?:2\.[68]|0[12])-(?:hd|turbo)", model),
            "请检查 T2A 模型",
        )
        return {
            "mode": "minimax-draft",
            "path": "/v1/t2a_v2",
            "payload": {
                "model": model,
                "text": spoken,
                "voice_setting": {"voice_id": voice},
                "stream": False,
                "output_format": "hex",
                "audio_setting": {"sample_rate": 32000, "format": "wav", "channel": 1},
            },
        }
    need(route == "jimeng" and model == "manual", "即梦仅支持已有授权干声导入")
    return {"mode": "import-only", "expected": "独立干声 PCM16 WAV", "text": spoken}


def plan(brief):
    brief = deepcopy(brief)
    fields(
        brief,
        "site cue use industry script overrides direction stem_sha256 fps first stop budget_fen options",
    )
    token(brief["site"])
    cue = token(brief["cue"])
    enum(brief["use"], ("internal", "commercial"))
    text(brief["direction"], 240)
    sha(brief["stem_sha256"])
    window = frame_window(brief["fps"], brief["first"], brief["stop"])
    termset = terms(
        {
            "industry": brief["industry"],
            "overrides": brief["overrides"],
            "lines": [{"id": cue, "script": brief["script"]}],
        }
    )
    need(not termset["issues"], "先消解术语或数字口径")
    line = termset["lines"][0]
    budget = integer(brief["budget_fen"], 0, 10**8)
    items = fields(brief["options"], " ".join(ROUTES))
    for o in items.values():
        fields(o, "model voice cap_fen")
        integer(o["cap_fen"], 0, budget)
    total = sum(o["cap_fen"] for o in items.values())
    need(total <= budget, "四路上限合计超出预算")
    subject = {
        "site": brief["site"],
        "cue": cue,
        "spoken": line["spoken"],
        "script": line["script"],
        "matches": line["matches"],
        "lexicon": termset["revision"],
        "direction": brief["direction"],
        "window": window,
    }
    tasks = {}
    for route in ROUTES:
        op = descriptor(route, items[route], subject["spoken"])
        tasks[route] = {
            **op,
            "subject_sha256": digest(subject),
            "request": digest([brief, route, op, subject]),
        }
    return {
        "schema": "frametrace.cast.v1",
        "subject": subject,
        "brief": brief,
        "routes": tasks,
        "reserve_fen": total,
        "orders": 0,
        "submitted": False,
        "signed_off": False,
    }


def minimax_audio(response):
    """Decode an already obtained non-streaming hex response. Never follow a URL."""
    need(
        type(response) is dict
        and type(response.get("base_resp")) is dict
        and type(response.get("data")) is dict,
        "T2A 响应不完整",
    )
    integer(response["base_resp"].get("status_code"), 0, 0)
    data = response["data"]
    integer(data.get("status"), 2, 2)
    raw = data.get("audio")
    need(
        type(raw) is str
        and 88 < len(raw) <= 24_000_000
        and re.fullmatch("[0-9A-Fa-f]+", raw),
        "缺少 T2A 完整十六进制声音",
    )
    wav = bytes.fromhex(raw)
    need(wav[:4] == b"RIFF" and wav[8:12] == b"WAVE", "T2A 请导出 WAV 原件")
    return wav


def intake(task, route, source, grant, receipt, today):
    """Single provider, fixed local files. Never accept voice proof by filename alone."""
    fields(
        receipt,
        "request actor voice fee_fen grant producer job transcript audio_sha256 recognizer",
    )
    need(route in ROUTES and task == plan(task["brief"]), "候选或讲稿不匹配")
    subject = task["subject"]
    options = task["brief"]["options"][route]
    expected = task["routes"][route]["request"]
    need(options["voice"] != "unassigned", "请先指定音色再重新出题")
    need(
        receipt["request"] == expected and receipt["voice"] == options["voice"],
        "请求版本或音色已变化",
    )
    token(receipt["actor"])
    token(receipt["job"])
    token(receipt["producer"])
    token(receipt["recognizer"])
    fee = integer(receipt["fee_fen"], 0, options["cap_fen"])
    need(sha256(source) == sha(receipt["audio_sha256"]), "原始 WAV 不匹配")
    g = fields(
        receipt["grant"], "owner site use start until revoked evidence_sha256 speaker"
    )
    need(
        g["speaker"] == receipt["actor"]
        and g["site"] == subject["site"]
        and g["use"] == task["brief"]["use"],
        "用途、讲者或项目不匹配",
    )
    need(
        type(grant) is bytes
        and 0 < len(grant) <= 8_000_000
        and sha256(grant) == sha(g["evidence_sha256"]),
        "许可原件不匹配",
    )
    need(
        not boolean(g["revoked"])
        and date.fromisoformat(g["start"]) <= today <= date.fromisoformat(g["until"]),
        "授权已过期、未生效或已撤销",
    )
    observed = text(receipt["transcript"], 500)
    report = asr_review(
        [{"id": 1, "text": subject["spoken"]}],
        [{"id": 1, "observed": observed}],
        [m["reading"] for m in subject["matches"]],
    )["cues"][0]
    need(
        report["matched"] and not report["missing"],
        "转写与同题讲稿不一致，请复核术语或重录",
    )
    a, b = subject["window"]
    voice, metrics = standardize(source, b - a)
    encoded = base64.b64encode(voice).decode()
    proof = license_check(
        {
            "site": subject["site"],
            "use": g["use"],
            "as_of": today.isoformat(),
            "grants": [
                {
                    "id": route,
                    "speaker": g["speaker"],
                    "owner": g["owner"],
                    "sites": [g["site"]],
                    "uses": [g["use"]],
                    "start": g["start"],
                    "until": g["until"],
                    "revoked": g["revoked"],
                    "evidence": g["evidence_sha256"],
                }
            ],
            "takes": [
                {
                    "id": route,
                    "line": subject["cue"],
                    "script_hash": digest(subject["spoken"]),
                    "wave": encoded,
                    "grant": route,
                    "speaker": g["speaker"],
                    "batch": receipt["job"],
                    "file_hash": sha256(voice),
                }
            ],
        }
    )
    return {
        "proof": proof["takes"][route],
        "wave": encoded,
        "metrics": metrics,
        "fee_fen": fee,
        "request": expected,
        "receipt": digest(receipt),
        "producer": receipt["producer"],
        "asr": report,
        "grant_owner": g["owner"],
    }


def codes():
    names = list("ABCD")
    secrets.SystemRandom().shuffle(names)
    return dict(zip(ROUTES, names, strict=True))


def jury(task, takes, mapping, ballots=()):
    """Prepare a public A-D ballot and a separate coordinator-only result."""
    need(
        set(mapping) == set(takes) == set(ROUTES)
        and sorted(mapping.values()) == list("ABCD"),
        "四路未齐或匿名编号重复",
    )
    for r in ROUTES:
        need(
            takes[r]["request"] == task["routes"][r]["request"], "候选未按同一版本生成"
        )
    spent = sum(takes[r]["fee_fen"] for r in ROUTES)
    need(spent <= task["brief"]["budget_fen"], "实际总额超预算")
    revision = digest([task, mapping, {r: takes[r]["receipt"] for r in ROUTES}])
    trial = {
        "script_hash": revision,
        "lexicon_hash": task["subject"]["lexicon"],
        "blind_ids": [{"id": mapping[r], "candidate": r} for r in ROUTES],
        "candidates": [
            {
                "id": r,
                "script_hash": revision,
                "lexicon_hash": task["subject"]["lexicon"],
                "license": r,
                "wave": takes[r]["wave"],
                # Neutral constant. Per-cue cost remains private and never breaks ties.
                "minute_cents": 0,
            }
            for r in ROUTES
        ],
        "reviews": [],
    }
    initial = score(trial)
    public_files = {
        f["name"]: base64.b64decode(f["base64"]) for f in initial["artifacts"]
    }
    similarity = screen(public_files)
    for pair in similarity["pairs"]:
        if pair["near"]:
            affected = [r for r in ROUTES if mapping[r] + ".wav" in pair["pair"]]
            raise ValueError("疑似近重复录音，请复核原件 " + " / ".join(affected))
    hashes = {key: sha256(public_files[key + ".wav"]) for key in "ABCD"}
    assignment = []
    for i, order in enumerate(("ABCD", "DCBA", "BDAC", "CADB"), 1):
        assignment.append(
            {
                "revision": initial["revision"],
                "seat": i,
                "reviewer": "",
                "scores": [
                    {
                        "id": c,
                        "audio_sha256": hashes[c],
                        "heard": False,
                        "clarity": None,
                        "natural": None,
                        "errors": None,
                    }
                    for c in order
                ],
            }
        )
    excluded = {
        v[k].casefold() for v in takes.values() for k in ("producer", "grant_owner")
    } | {v["proof"]["speaker"].casefold() for v in takes.values()}
    seen = set()
    for row in ballots:
        fields(row, "revision seat reviewer scores")
        seat = integer(row["seat"], 1, 4)
        reviewer = token(row["reviewer"])
        need(
            seat not in seen and reviewer.casefold() not in excluded,
            "重复席位或存在利害关系",
        )
        seen.add(seat)
        target = assignment[seat - 1]
        need(row["revision"] == target["revision"], "试卷过期，请重新试听")
        need(type(row["scores"]) is list and len(row["scores"]) == 4, "须评满四路")
        scores = []
        for v, ref in zip(row["scores"], target["scores"], strict=True):
            fields(v, "id audio_sha256 heard clarity natural errors")
            need(
                v["id"] == ref["id"]
                and v["audio_sha256"] == ref["audio_sha256"]
                and boolean(v["heard"]),
                "音频、顺序或收听声明无效",
            )
            scores.append({k: v[k] for k in ["id", "clarity", "natural", "errors"]})
        trial["reviews"].append(
            {"reviewer": reviewer, "revision": row["revision"], "scores": scores}
        )
    scored = score(trial)
    winner = scored["winner"]
    # Use a full counterbalanced pair. An odd vote remains locked.
    balanced = seen in ({1, 2}, {3, 4}, {1, 2, 3, 4})
    if not balanced:
        winner = None
    selected = next((r for r in ROUTES if mapping[r] == winner), None)
    private = {
        "revision": scored["revision"],
        "assignment": mapping,
        "similarity": similarity,
        "winner": selected,
        "state": "candidate" if selected else "hold",
        "scores": scored["scores"],
        "reviewers": scored["count"],
        "balanced": balanced,
        "fees_fen": spent,
        "metrics": {k: v["metrics"] for k, v in takes.items()},
        "ballot_sha256": digest(list(ballots)),
        "source_sha256": {k: v["receipt"] for k, v in takes.items()},
        "signed_off": False,
        "commercial_clearance": False,
        "human_review": True,
    }
    return private, assignment, dict(sorted(public_files.items()))
