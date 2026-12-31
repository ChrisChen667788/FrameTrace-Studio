"""Role-specific rehearsal output; no external generation or authorizations."""

import io
import json
import wave
import zipfile

from ..advisor import cases_bank as legacy
from ..advisor.cases_core import (
    boolean,
    digest,
    enum,
    instant,
    integer,
    need,
    rows,
    sha,
    text,
    token,
)
from .core import artifact, code, decode, fields, flat
from .roles import active


def clock(ms):
    t, ms = divmod(ms, 1000)
    m, s = divmod(t, 60)
    return f"{m // 60:02}:{m % 60:02}:{s:02},{ms:03}"


def voice_samples(cue, binding, limit):
    wav = decode(cue["clip"])
    need(
        sha(cue["binding"]) == digest([binding, code(wav)]),
        "素材与声线、措辞或词表版本不一致",
    )
    try:
        with wave.open(io.BytesIO(wav), "rb") as r:
            need(
                (r.getnchannels(), r.getsampwidth(), r.getframerate(), r.getcomptype())
                == (1, 2, 16000, "NONE"),
                "音频须为单声道 PCM 16 kHz 16 位",
            )
            length = r.getnframes()
            need(0 < length <= limit, "音频超过本句时长")
            data = r.readframes(length)
            need(len(data) == length * 2 and any(data), "素材截断或全静音")
            return data
    except (EOFError, wave.Error) as e:
        raise ValueError("录音格式错误") from e


def encode_pcm(data):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        w.writeframes(data)
    return stream.getvalue()


def project(d):
    fields(d, "role questions at fps reveal_frame voices cues")
    role = enum(d["role"], ("teacher", "student"))
    fps = integer(d["fps"], 1, 60)
    reveal = integer(d["reveal_frame"], 1, 600 * fps)
    now = instant(d["at"])
    paper = legacy.quiz(d)
    private = [flat(text(q["basis"], 500)) for q in d["questions"]]
    need(
        not any(
            key and key in flat(json.dumps(paper["questions"], ensure_ascii=False))
            for key in private
        ),
        "题卷含讲师备注",
    )
    scripts = {q["id"]: q for q in d["questions"]}
    voices = d["voices"]
    need(type(voices) is dict and 1 <= len(voices) <= 6, "须指定一至六条声轨")
    used = set()
    for speaker, v in voices.items():
        token(speaker)
        fields(v, "voice approved until pronunciation")
        voice = token(v["voice"])
        need(voice not in used, "两种角色不得复用同一音色")
        used.add(voice)
        lex = v["pronunciation"]
        need(type(lex) is dict and len(lex) <= 64, "词表格式错误")
        for k, s in lex.items():
            text(k, 48)
            text(s, 64)
        need(
            boolean(v["approved"]) and now < instant(v["until"]), "音色未批准或授权过期"
        )
    seen = set()
    timeline = []
    recordings = []
    previous = 0
    captions = []
    for i, (key, c) in enumerate(rows(d["cues"]).items(), 1):
        fields(c, "id question speaker voice start end kind", "clip binding")
        who = token(c["speaker"])
        v = voices[who]
        need(token(c["voice"]) == v["voice"], "音色与指定说话人不一致")
        question = token(c["question"])
        q = scripts[question]
        kind = enum(c["kind"], ("prompt", "answer"))
        start = integer(c["start"], previous, 600 * fps)
        end = integer(c["end"], start + 1, 600 * fps)
        if kind == "prompt":
            need(end <= reveal, "题目须留在作答时间内")
            seen.add(question)
            line = text(q["prompt"], 400)
        else:
            need(
                role == "teacher" and start >= reveal and question in seen,
                "学员包、作答时段或无题目的片段禁止带入题解",
            )
            line = f"{q['answer']}。{text(q['basis'], 500)}"
        binding = [role, question, kind, who, v["voice"], v["pronunciation"], line]
        row = {
            "id": key,
            "question": question,
            "track": 1 + sorted(voices).index(who),
            "start": start,
            "end": end,
            "text": line,
        }
        if "clip" in c:
            samples = voice_samples(
                c, binding, end * 16000 // fps - start * 16000 // fps
            )
            recordings.append((row["track"], start * 16000 // fps, samples))
            row["sample_sha"] = code(samples)
        else:
            need("binding" not in c, "缺少绑定音轨")
        timeline.append(row)
        captions.append(
            f"{i}\n{clock(start * 1000 // fps)} --> {clock(end * 1000 // fps)}\n{line}\n\n"
        )
        previous = end
    need(seen == scripts.keys(), "缺少题目旁白")
    files = {"subtitles.srt": ("application/x-subrip", "".join(captions).encode())}
    if len(recordings) == len(timeline):
        n = previous * 16000 // fps
        need(n * 2 * len(voices) <= 5 * 1024**2, "请分段输出声轨")
        for t in sorted({v[0] for v in recordings}):
            buf = bytearray(n * 2)
            for track, s, data in recordings:
                if t == track:
                    buf[s * 2 : s * 2 + len(data)] = data
            files[f"track-{t}.wav"] = ("audio/wav", encode_pcm(buf))
    return {
        "paper": paper,
        "fps": fps,
        "timeline": timeline,
        "reveal_frame": reveal,
        "pending": len(timeline) - len(recordings),
        "role": role,
    }, files


def course(d):
    result, files = project(d)
    pending = result["pending"]
    return {
        **result,
        "state": "waiting" if pending else "listening",
        "issues": ["待配音，未输出音轨"]
        if pending
        else ["待授权人复听，未核验音源或声纹"],
        "artifacts": [artifact(k, m, data) for k, (m, data) in files.items()],
    }


def serialize(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def pack(members):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        for name, data in sorted(members.items()):
            z.writestr(zipfile.ZipInfo(name), data)
    return stream.getvalue()


def inspect(blob, members):
    """Read only fixed member names. Refuse hidden extras, duplicate or compressed entries."""
    if not blob.startswith(b"PK\x03\x04") or len(blob) > 6 * 1024**2:
        return ["教材格式或大小异常"]
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            names = z.namelist()
            missing = sorted(members.keys() - set(names))
            if missing:
                return ["缺少依赖 " + name for name in missing]
            if len(names) != len(members):
                return ["未登记文件或重复项"]
            for info in z.infolist():
                expected = members[info.filename]
                if (
                    info.file_size != len(expected)
                    or info.compress_type != 0
                    or info.flag_bits
                    or z.read(info) != expected
                ):
                    return ["内容漂移 " + info.filename]
            if blob != pack(members):
                return ["包结构变化或夹带数据"]
    except (
        zipfile.BadZipFile,
        UnicodeError,
        ValueError,
        NotImplementedError,
        RuntimeError,
    ):
        return ["教材损坏，恢复此前原件"]
    return []


def reopen(d):
    fields(d, "scope grant at source", "package recheck")
    scope = d["scope"]

    def allowed(g):
        return (
            active(scope, g, d["at"], "play") and scope["role"] == d["source"]["role"]
        )

    denied = {"state": "denied", "issues": ["当前角色、播放期限或工程范围不符"]}
    if not allowed(d["grant"]):
        return denied
    need(d["source"]["at"] == d["at"], "以复开时点重核音色和课程授权")
    result, assets = project(d["source"])
    members = {k: raw for k, (_, raw) in assets.items()}
    paper = result.pop("paper")
    members["questions.json"] = serialize(paper["questions"])
    if scope["role"] == "teacher":
        members["explanations.json"] = serialize(paper["explanations"])
    members["timeline.json"] = serialize(result)
    members["script.txt"] = "\n".join(v["text"] for v in result["timeline"]).encode()
    manifest = {
        "simulation": True,
        "scope": digest(scope),
        "role": scope["role"],
        "dependencies": {k: code(v) for k, v in members.items()},
        "questions": [
            {"id": q["id"], "question_sha": digest(q)} for q in paper["questions"]
        ],
    }
    members["manifest.json"] = serialize(manifest)
    blob = decode(d["package"], 6 * 1024**2) if "package" in d else pack(members)
    errors = inspect(blob, members)
    if not allowed(d.get("recheck", d["grant"])):
        return denied
    if errors:
        return {"state": "quarantine", "issues": errors}
    output = {
        "state": "waiting" if result["pending"] else "reopened",
        "issues": ["待配音，包内仅供预演"] if result["pending"] else [],
        "manifest": manifest,
        "package_sha": code(blob),
    }
    if "package" not in d:
        output["artifacts"] = [
            artifact(f"{scope['role']}-preview.zip", "application/zip", blob)
        ]
    return output
