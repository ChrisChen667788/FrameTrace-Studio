"""Frame-locked editorial checks for local Mandarin takes and industrial Foley."""

import hashlib
import json
import math
import re
import unicodedata
import wave
from pathlib import Path

RATE = 48000
FPS = 24
SPF = RATE // FPS


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checked_take(folder, row):
    """Tie a take to the actual narration, pronunciation and source audio."""
    name = f"{row['id']:03d}"
    path = folder / (name + ".wav")
    proof = folder / (name + ".json")
    if path.is_symlink() or proof.is_symlink():
        raise ValueError("音源和取样记录不接受链接")
    data = json.loads(proof.read_text("utf-8"))
    if any(data.get(k) != row[k] for k in ("id", "text", "pinyin")) or digest(
        path
    ) != data.get("sha256"):
        raise ValueError("音轨或读音与核验记录不符")
    with wave.open(str(path), "rb") as f:
        if (
            (f.getnchannels(), f.getsampwidth(), f.getframerate()) != (1, 2, 24000)
            or f.getnframes() != data["samples"]
            or not 2400 <= f.getnframes() <= 576000
        ):
            raise ValueError("取样规格不符")
        if len(f.readframes(f.getnframes())) != f.getnframes() * 2:
            raise ValueError("音轨被截断")
    return path, data


def select_takes(script, base, retakes):
    ids = [row["id"] for row in script]
    if not ids or ids != list(range(1, len(ids) + 1)) or set(retakes) - set(ids):
        raise ValueError("补录或脚本编号不连续")
    edits = []
    profile = None
    for row in script:
        i = row["id"]
        path, record = checked_take(retakes.get(i, base), row)
        current = tuple(record.get(k) for k in ("model", "presets", "vocab", "voice"))
        if not all(current) or profile and profile != current:
            raise ValueError("录音模型或音色不一致")
        profile = current
        audit = {
            "id": i,
            "sha256": record["sha256"],
            "voice": record["voice"],
            "speed": record["speed"],
        }
        if i in retakes:
            original = base / path.name
            if original.is_symlink() or original.samefile(path):
                raise ValueError("补录不能覆盖或复用原件")
            audit["replaces"] = digest(original)
            if audit["replaces"] == audit["sha256"]:
                raise ValueError("补录与原件相同")
        edits.append((path, audit))
    return edits


def place(lengths, *, shot_frames=240, margin=9, gap=10):
    """Place pairs inside locked shots. All offsets are exact video frames."""
    if (
        not lengths
        or len(lengths) % 2
        or any(type(n) is not int or n <= 0 for n in lengths)
    ):
        raise ValueError("每个镜头需要两个非空片段")
    if any(type(n) is not int or n < 1 for n in (shot_frames, margin, gap)):
        raise ValueError("镜头或留白参数不合规")
    cues = []
    for i in range(0, len(lengths), 2):
        a, b = [math.ceil(x / SPF) for x in lengths[i : i + 2]]
        free = shot_frames - 2 * margin - a - b - gap
        if free < 0:
            raise ValueError(f"第 {i // 2 + 1} 个镜头偏长，需缩稿或重录")
        t = i // 2 * shot_frames + margin + free // 3
        u = t + a + gap + free // 3
        cues.extend([(t, t + a), (u, u + b)])
    return cues


def timecode(frame, *, vtt=False):
    n = frame * 1000 // FPS
    return f"{n // 3600000:02}:{n // 60000 % 60:02}:{n // 1000 % 60:02}{'.' if vtt else ','}{n % 1000:03}"


def subtitles(cues, texts, *, vtt=False):
    blocks = ["WEBVTT"] if vtt else []
    last = -1
    if len(cues) != len(texts) or not texts:
        raise ValueError("字幕与音轨数量不符")
    for i, ((a, b), text) in enumerate(zip(cues, texts, strict=True), 1):
        if (
            type(a) is not int
            or type(b) is not int
            or not last < a < b
            or not text.strip()
            or any(c in text for c in ("\n", "\r", "-->", "<", ">"))
        ):
            raise ValueError("字幕重叠或含非法控制字符")
        last = b
        blocks.append(f"{i}\n{timecode(a, vtt=vtt)} --> {timecode(b, vtt=vtt)}\n{text}")
    return "\n\n".join(blocks) + "\n"


def cues_of(srt):
    pattern = r"(\d+)\n(\d+:\d\d:\d\d,\d{3}) --> (\d+:\d\d:\d\d,\d{3})\n([^\n]+)"

    def to_frame(text):
        h, m, s, ms = map(int, re.split("[:,]", text))
        if m > 59 or s > 59:
            raise ValueError("时码越界")
        return round(((h * 3600 + m * 60 + s) * 1000 + ms) * FPS / 1000)

    rows = []
    for i, b in enumerate(srt.strip().split("\n\n"), 1):
        m = re.fullmatch(pattern, b)
        if not m or int(m[1]) != i:
            raise ValueError("字幕格式异常")
        rows.append((to_frame(m[2]), to_frame(m[3]), m[4]))
    subtitles([(a, b) for a, b, _ in rows], [text for _, _, text in rows])
    return rows


def map_contacts(events, windows, *, shot_frames=240):
    """Map original event times through each replay. Never infer event numbers from visuals."""
    mapped = []
    for start, lo, hi in windows:
        if (
            type(start) is not int
            or start < 0
            or not 0 <= lo < hi
            or not math.isfinite(hi)
            or shot_frames < 2
        ):
            raise ValueError("回放区间错误")
        for n, e in enumerate(events):
            t = e["t"]
            energy = e.get("released_j", 0)
            if (
                not math.isfinite(t)
                or not 0 <= t
                or not math.isfinite(energy)
                or energy < 0
            ):
                raise ValueError("非法事件")
            if lo <= t < hi:
                k = start + (shot_frames - 1) * (t - lo) / (hi - lo)
                mapped.append(
                    {
                        "event": n,
                        "shot": start,
                        "sample": round(k * SPF),
                        "energy": energy,
                    }
                )
    return sorted(mapped, key=lambda event: event["sample"])


def asr_review(script, observations, terms):
    """Do not count homophones or number substitutions as verbatim matches."""

    def clean(s):
        # Keep script-specific letters, numbers and combining marks. Dropping
        # all non-ASCII text could otherwise hide a foreign-language mismatch.
        return "".join(
            c
            for c in unicodedata.normalize("NFC", s)
            if c.isalnum() or unicodedata.category(c).startswith("M")
        )

    if not script or [s["id"] for s in observations] != [s["id"] for s in script]:
        raise ValueError("转写句号缺失或重复")
    reports = []
    for row, result in zip(script, observations, strict=True):
        ref = clean(row["text"])
        hyp = clean(result["observed"])
        if not ref or len(hyp) > 500:
            raise ValueError("转写长度异常")
        costs = list(range(len(hyp) + 1))
        for i, c in enumerate(ref, 1):
            prev, costs = costs, [i]
            for j, d in enumerate(hyp, 1):
                costs.append(min(costs[-1] + 1, prev[j] + 1, prev[j - 1] + (c != d)))
        missing = [w for w in terms if w in ref and w not in hyp]
        reports.append(
            {
                "id": row["id"],
                "matched": ref == hyp,
                "errors": costs[-1],
                "characters": len(ref),
                "missing": missing,
                "transcript": hyp,
            }
        )
    return {
        "cues": reports,
        "cer": sum(x["errors"] for x in reports)
        / sum(x["characters"] for x in reports),
        "human_review": True,
    }


def replay(input_file):
    from .fusion import CUTS, RANGES

    raw = input_file.read_bytes()
    data = json.loads(raw)
    if data.get("fps") != FPS or not data["frames"]:
        raise ValueError("物理缓存时基不符")
    windows = [(CUTS[i + 2] - 1, lo, hi) for i, (lo, hi) in enumerate(RANGES)]
    events = map_contacts(data["events"], windows)
    for item in events:
        original = data["events"][item["event"]]
        frame = min(data["frames"], key=lambda row: abs(row["t"] - original["t"]))
        points = {p["id"]: p["x"] for p in frame["particles"]}
        a, b = original["pair"]
        if (
            a == b
            or a not in points
            or b not in points
            or abs(frame["t"] - original["t"]) > 1 / FPS
        ):
            raise ValueError("断键粒子或时间不可信")
        x = (points[a] + points[b]) / 2
        if not math.isfinite(x):
            raise ValueError("非有限声像坐标")
        item.update(pan=max(-0.65, min(0.65, x * 0.65)), pair=[a, b], t=original["t"])
    return {
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "source_count": len(data["events"]),
        "events": events,
    }


def check_edit(edit, srt, physics=None):
    if edit.get("rate") != RATE or edit.get("fps") != FPS:
        raise ValueError("采样和视频时基不符")
    n = edit["samples_per_channel"]
    cues = cues_of(srt)
    if len(cues) != len(edit["takes"]) or n != len(cues) * 120 * SPF or len(cues) % 2:
        raise ValueError("字幕或采样总量不符")
    for i, (line, take) in enumerate(zip(cues, edit["takes"], strict=True)):
        a, b, _ = line
        if (take["id"], take["start_frame"], take["end_frame"]) != (i + 1, a, b):
            raise ValueError("字幕帧边界与调度不符")
        x, y = take["start_sample"], take["end_sample"]
        if not (
            x == a * SPF
            and x < y
            and (b - 1) * SPF < y <= b * SPF
            and i // 2 * 240 <= a < b <= (i // 2 + 1) * 240
        ):
            raise ValueError("音轨采样窗与镜头错位")
    if edit["events"] or "source_sha256" in edit:
        from .fusion import LENGTH

        if n != LENGTH * SPF:
            raise ValueError("事件回放需要与整段镜头表等长")
        if physics is None:
            raise ValueError("事件轨必须绑定仿真缓存")
        source = replay(physics)
        if any(edit.get(k) != v for k, v in source.items()):
            raise ValueError("仿真版本或声音事件映射不一致")
    elif physics is not None:
        raise ValueError("未绑定事件轨")
    return cues


def loudness(report):
    if not all(
        type(report.get(k)) in (int, float) and math.isfinite(report[k])
        for k in ("i", "tp", "lra")
    ):
        raise ValueError("响度不完整")
    if not (
        -17.5 <= report["i"] <= -14.5
        and report["tp"] <= -1.5
        and 0 <= report["lra"] <= 9
    ):
        raise ValueError("不符合内部试听电平")
    return True


def manifest(folder, stems):
    if stems not in (["narration", "plant"], ["narration", "plant", "impacts"]):
        raise ValueError("分轨清单异常")
    names = [
        "edit.json",
        "narration.srt",
        "narration.vtt",
        "mix.wav",
        *(f"{x}.wav" for x in stems),
    ]
    if any((folder / n).is_symlink() or not (folder / n).is_file() for n in names):
        raise ValueError("缺失原件或存在外部引用")
    return {
        "files": {n: digest(folder / n) for n in names},
        "signed_off": False,
        "rights": "unreviewed",
        "review_required": True,
    }


def verify_manifest(folder, reference):
    stems = ["narration", "plant"]
    if "impacts.wav" in reference["files"]:
        stems.append("impacts")
    if manifest(folder, stems) != reference:
        raise ValueError("与已有交付清单不符")
    return True
