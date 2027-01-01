"""Read-only local inventory, acoustic checks and a future request draft. No model loads."""

import json
from pathlib import Path

from .advisor.cases_core import need, sha
from .cg_cast import API_MODEL, LOCAL, plan
from .cg_cast_audio import standardize, unpack
from .cg_sound import asr_review, cues_of
from .power_review.common import sha256


def index_files(root, name):
    # Stat only. Do not demand-load large weights during the Cycles job.
    index = json.loads((root / "checks" / (name + ".json")).read_bytes())
    total = 0
    weights = 0
    model = root / "models" / name
    for filename, record in index["files"].items():
        target = model / filename
        need(
            not Path(filename).is_absolute()
            and model.resolve() in target.resolve().parents,
            "索引越界",
        )
        if filename.endswith(".safetensors"):
            weights += 1
            need(target.stat().st_size == record["bytes"], "权重分片缺失或长度不符")
            total += target.stat().st_size
    need(weights > 0, "未找到权重分片")
    return {
        "revision": index["revision"],
        "weight_shards": weights,
        "weight_bytes": total,
        "hash_verified": False,
    }


def probe(root, profile):
    model, codec = LOCAL[profile]
    m = index_files(root, model)
    c = index_files(root, codec)
    label = root / "output" / ("试听-" + profile)
    sample = json.loads(label.with_suffix(".json").read_bytes())
    wav = label.with_suffix(".wav").read_bytes()
    need(
        sample["profile"] == profile
        and sample["model"] == model
        and sample["codec"] == codec
        and sample["revision"] == m["revision"]
        and sample["codec_revision"] == c["revision"]
        and sha(sample["sha256"]) == sha256(wav),
        "样音与模型索引不符",
    )
    hz, ch, raw = unpack(wav)
    need(
        (hz, ch, len(raw))
        == (sample["sample_rate"], sample["channels"], sample["frames"] * 2 * ch),
        "样音回读信息与记录不符",
    )
    _, metrics = standardize(wav, 480000)
    return {
        "model": m,
        "codec": c,
        "sample": metrics,
        "verified_script": False,
        "eligible": False,
    }


def _audio_source(audio):
    from .cg_sound import verify_manifest

    mix = audio / "final"
    check = audio / "check-final.json"
    transcript = audio / "final-asr.json"
    need(
        not any(p.is_symlink() for p in (audio, mix, check, transcript)),
        "不接受外链原件",
    )
    reference = json.loads(check.read_bytes())["manifest"]
    verify_manifest(mix, reference)
    files = {
        k: (mix / k).read_bytes() for k in ("narration.wav", "mix.wav", "narration.srt")
    }
    for key, raw in files.items():
        need(sha256(raw) == reference["files"][key], "分轨版本不符")
    asr = json.loads(transcript.read_bytes())
    need(
        asr["audio"] == reference["files"]["mix.wav"]
        and asr["srt"] == reference["files"]["narration.srt"],
        "离线转写不对应此版混音",
    )
    return (
        {k: files[k + ".wav"] for k in ("mix", "narration")},
        files["narration.srt"],
        asr,
    )


def archive(audio, moss):
    sources = {key: probe(moss, key) for key in LOCAL}
    raw, srt, asr = _audio_source(audio)
    cues = cues_of(srt.decode())
    script = [{"id": i, "text": t} for i, (_, _, t) in enumerate(cues, 1)]
    transcripts = [{"id": t["id"], "observed": t["transcript"]} for t in asr["cues"]]
    checked = asr_review(script, transcripts, ["球磨机", "齿轮", "钢球", "矿团"])
    rawstems = raw["narration"]
    _, ch, data = unpack(rawstems, stem=True)
    need(len(data) == ch * 2 * 48000 * 60, "干声时基不符")
    contested = [x["id"] for x in checked["cues"] if not x["matched"]]
    first, stop, script = cues[contested[0] - 1 if contested else 0]
    trial = {
        "industry": "mining",
        "script": script,
        "overrides": [],
        "direction": "普通话，工业技术解说。按术语表逐词核读，保持同一时长。",
        "site": "mill-internal",
        "cue": "review-" + str(contested[0] if contested else 1),
        "fps": 24,
        "first": first,
        "stop": stop,
        "stem_sha256": sha256(rawstems),
        "use": "internal",
        "budget_fen": 0,
        "options": {
            "moss_api": {"voice": "default", "model": API_MODEL, "cap_fen": 0},
            "moss_local": {"voice": "default", "model": "bf16", "cap_fen": 0},
            "minimax": {
                "voice": "male-qn-qingse",
                "model": "speech-2.8-hd",
                "cap_fen": 0,
            },
            "jimeng": {"voice": "unassigned", "model": "manual", "cap_fen": 0},
        },
    }
    plan(trial)
    detail = {
        "archive_only": True,
        "providers_run": [],
        "historical_local": sources,
        "asr_recheck": checked,
        "review_cues": contested,
        "authenticated_comparison": False,
        "winner": None,
        "signed_off": False,
    }
    summary = {
        "title": "四路配音候选",
        "metrics": {
            "历史 MOSS 样音": "2 条 · 未参与排名",
            "原片转写吻合": f"{len(cues) - len(contested)} / {len(cues)} 句",
            "四路同稿": "0 / 4",
            "云端订单": 0,
            "盲评结论": "暂不替换",
        },
        "pending": [
            "需同稿授权干声和许可原件",
            "需独立盲听和术语复核",
            "即梦仅支持授权导入",
        ],
        "signed_off": False,
    }
    return detail, summary, trial


def review_cue(audio, cue):
    """Read the selected line of the old mix and stem. Keep all channels and samples."""
    import base64
    import io
    import wave
    from html import escape

    from .advisor.cases_core import integer
    from .cg_sound import FPS

    raw, srt, log = _audio_source(audio)
    cues = cues_of(srt.decode())
    n = integer(cue, 1, len(cues))
    first, stop, script = cues[n - 1]
    need(
        len(log["cues"]) == len(cues) and log["cues"][n - 1]["id"] == n,
        "缺少对应识别记录",
    )
    recorded = log["cues"][n - 1]["transcript"]
    a, b = (x * 48000 // FPS for x in (first, stop))
    sections = []
    met = {
        "cue": n,
        "frames": [first, stop],
        "samples": [a, b],
        "script": script,
        "transcript": recorded,
        "srt_sha256": sha256(srt),
        "checks": {},
        "signed_off": False,
    }
    for key, label in [("narration", "旁白干轨"), ("mix", "完整混音")]:
        rate, ch, pcm = unpack(raw[key], stem=True)
        need(b * 2 * ch <= len(pcm), "声音未覆盖整句")
        segment = pcm[a * 2 * ch : b * 2 * ch]
        fp = io.BytesIO()
        with wave.open(fp, "wb") as f:
            f.setparams((ch, 2, rate, 0, "NONE", ""))
            f.writeframes(segment)
        part = fp.getvalue()
        need(unpack(part) == (rate, ch, segment), "截取回读不一致")
        met["checks"][key] = {
            "original": sha256(raw[key]),
            "excerpt": sha256(part),
            "channels": ch,
        }
        data = base64.b64encode(part).decode()
        sections.append(
            f'<p>{label}</p><audio controls aria-label="{label}" src="data:audio/wav;base64,{data}"></audio>'
        )
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; media-src data:">
<title>镜证 · 原声复核</title>
<style>
body{{font:17px/1.75 system-ui,sans-serif;color:#f1f4f6;background:#141b23;color-scheme:dark;padding:5vw;margin:auto;max-width:680px}}
b,summary{{color:#89e3cf}}small{{color:#c0c7cf}}audio{{width:100%}}details{{margin-top:32px;background:#202c38;padding:16px;border-radius:8px}}
summary{{cursor:pointer}}h1{{font-size:26px}}
</style>
<b>镜证　/　原声复核</b><h1>第 {n} 句 · {first / FPS:.3f} – {stop / FPS:.3f} 秒</h1>
<small>请先听干轨，再听带环境声的混音，记下听到的术语。音频保留原始声道与音量。</small>
{"".join(sections)}
<details><summary>展开查看讲稿与历史转写</summary>
<p>讲稿　{escape(script)}</p><p>转写　{escape(recorded)}</p>
<small>转写差异可能来自同音字，需核对实际发音、重音和背景遮蔽。</small></details>
<p><small>仅限项目内复听。页面不会提交结论，也不会替换原声。</small></p></html>"""
    return page.encode(), met
