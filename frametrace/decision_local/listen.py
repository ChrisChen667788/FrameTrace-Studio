"""Audition individual pronunciations, then bind listening records to immutable audio."""

import hashlib
import re
import subprocess
import unicodedata
import wave
from pathlib import Path
from tempfile import TemporaryDirectory

from ..advisor.cli import _parse
from ..advisor.datafilm import integer, rows
from ..decision_next import check, glossary, key
from .files import digest, emit, output

RATE = 16000


def pcm(path, *, seconds=120):
    with wave.open(str(path), "rb") as wav:
        check(
            (wav.getframerate(), wav.getnchannels(), wav.getsampwidth())
            == (RATE, 1, 2),
            "需要单声道 16 kHz PCM16",
        )
        samples = wav.getnframes()
        check(0 < samples <= RATE * seconds, f"音轨须在 {seconds} 秒以内")
        data = wav.readframes(samples)
        check(len(data) == samples * 2 and any(data), "音轨截断或静音")
        return data


def write_wave(path, data):
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        wav.writeframes(data)


def synthesize(locale, text):
    check("[[" not in text and "]]" not in text, "不允许语音控制指令")
    with TemporaryDirectory() as tmp:
        source = Path(tmp) / "voice.aiff"
        subprocess.run(
            [
                "/usr/bin/say",
                "-v",
                {"zh": "Tingting", "en": "Samantha"}[locale],
                "-o",
                str(source),
                "-f",
                "-",
            ],
            input=text.encode("utf-8"),
            capture_output=True,
            check=True,
            timeout=45,
        )
        audio = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-f",
                "aiff",
                "-i",
                str(source),
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-f",
                "s16le",
                "-",
            ],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
        check(0 < len(audio) <= RATE * 2 * 60 and any(audio), "未生成有效语音")
        return audio


def _label(text):
    return unicodedata.normalize("NFKC", text).casefold()


def listen(data, destination):
    glossary(data)  # Reuse the catalogue, locale and restricted-alias checks.
    aliases = {}
    for term in data["terms"]:
        check(type(term.get("brand", False)) is bool)
        for alias in term["aliases"]:
            options = aliases.setdefault(_label(alias), {})
            check(term["id"] not in options, "同一术语有重复的规范化别名")
            options[term["id"]] = term
    with output(destination) as stage:
        lines = []
        clips = {}
        unresolved = []
        cursor = 0
        check(
            sum(len(s["parts"]) for s in data["sentences"]) <= 300,
            "一次最多 300 个片段",
        )
        for index, sentence in enumerate(data["sentences"], 1):
            locale = sentence["locale"]
            line = bytearray()
            parts = []
            resolved = True
            for n, part in enumerate(sentence["parts"], 1):
                if isinstance(part, str):
                    line.extend(synthesize(locale, part))
                    continue
                check(set(part) <= {"alias", "choice"})
                candidates = aliases.get(_label(part["alias"]))
                check(candidates, "术语未登记")
                choice = part.get(
                    "choice", next(iter(candidates)) if len(candidates) == 1 else None
                )
                if choice is not None:
                    check(choice in candidates, "读法不属于此别名")
                else:
                    unresolved.append([index, n])
                    resolved = False
                options = []
                for tid, term in candidates.items():
                    reading = term["full"] if term.get("brand") else term[locale]
                    clip = (tid, locale)
                    if clip not in clips:
                        check(len(clips) < 300, "每批最多 300 个读法")
                        path = stage / f"term-{len(clips) + 1:03}.wav"
                        write_wave(path, synthesize(locale, reading))
                        clips[clip] = {
                            "term": tid,
                            "locale": locale,
                            "reading": reading,
                            "phonetic": term["phonetic"],
                            "file": path.name,
                            "sha256": digest(path),
                        }
                    options.append(clips[clip])
                record = {
                    "part": n,
                    "alias": part["alias"],
                    "choice": choice,
                    "options": options,
                }
                if choice:
                    start = len(line) // 2
                    line.extend(pcm(stage / clips[choice, locale]["file"]))
                    record.update(start=start, end=len(line) // 2)
                parts.append(record)
            entry = {"line": index, "locale": locale, "terms": parts}
            if resolved:
                path = stage / f"line-{index:03}.wav"
                check(len(line) <= 2 * RATE * 120, "单句超过 120 秒，请拆分预听")
                write_wave(path, line)
                entry.update(
                    file=path.name, sha256=digest(path), samples=len(line) // 2
                )
                cursor += len(line) // 2
            else:
                for part in parts:
                    part.pop("start", None)
                    part.pop("end", None)
            check(cursor <= RATE * 1800, "请按 30 分钟以内分段")
            lines.append(entry)
        report = {
            "rate": RATE,
            "source": "local_say",
            "lines": lines,
            "unresolved": unresolved,
            "unique_clips": len(clips),
            "independent_acceptance": False,
        }
        emit(stage / "listen.json", report)
        from .player import build

        build(stage, report)
        return {
            "manifest": digest(stage / "listen.json"),
            "clips": len(clips),
            "lines": len(lines),
            "unresolved": unresolved,
            "audio_checked": False,
        }


def _read(path, limit=900_000):
    check(path.is_file() and not path.is_symlink(), "缺失、链接或无效的试听记录")
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    return _parse(raw, limit), hashlib.sha256(raw).hexdigest()


def _audio(folder, manifest):
    check(not folder.is_symlink() and folder.is_dir(), "需要独立预听目录")
    report, actual = _read(folder / "listen.json", 128_000_000)
    check(actual == manifest, "预听清单不一致")
    check(report["unresolved"] == [], "需先指定冲突词的读法并重新预听")
    check(
        integer(report["rate"]) == RATE and report["source"] == "local_say",
        "预听采样率或来源不一致",
    )
    expected = set()
    clips = {}
    pronunciations = {}
    positions = []
    selected_ids = set()
    terms = 0

    def verify(item):
        path = folder / item["file"]
        check(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= 2 * RATE * 120 + 4096
            and digest(path) == item["sha256"],
            "预听音轨已变化",
        )
        return path

    for i, line in enumerate(rows(report["lines"], hi=300), 1):
        name = line["file"]
        check(
            name == f"line-{i:03}.wav"
            and integer(line["line"]) == i
            and line["locale"] in ("zh", "en"),
            "预听句号或语言错误",
        )
        data = pcm(verify(line))
        check(integer(line["samples"]) == len(data) // 2, "预听句长错误")
        expected.add(name)
        prior_part = prior_end = 0
        for part in rows(line["terms"], lo=0, hi=300):
            terms += 1
            check(terms <= 300, "一次最多 300 个片段")
            prior_part = integer(part["part"], prior_part + 1, 300)
            start = integer(part["start"], prior_end, line["samples"] - 1)
            prior_end = integer(part["end"], start + 1, line["samples"])
            options = {}
            for opt in rows(part["options"], hi=300):
                file = opt["file"]
                term = key(opt["term"])
                locale = opt["locale"]
                check(
                    locale == line["locale"]
                    and term not in options
                    and re.fullmatch(r"term-\d{3}\.wav", file),
                    "读法或文件标识不一致",
                )
                check(
                    pronunciations.setdefault((term, locale), file) == file,
                    "读法重复绑定",
                )
                if file in clips:
                    check(clips[file] == opt, "同一音频存在冲突的读法")
                else:
                    check(len(clips) < 300, "读法过多")
                    verify(opt)
                    clips[file] = opt
                options[term] = file
            choice = key(part["choice"])
            check(choice in options, "读法未选定")
            filename = options[choice]
            check(
                data[start * 2 : prior_end * 2] == pcm(folder / filename),
                "读法音轨与句内样点不一致",
            )
            expected.add(filename)
            selected_ids.add(choice)
            positions.append(
                {
                    "line": i,
                    "part": prior_part,
                    "term": choice,
                    "clip": filename,
                    "sentence": name,
                    "start": start,
                    "end": prior_end,
                }
            )
    check(integer(report["unique_clips"]) == len(clips), "预听词数不符")
    return expected, positions, len(selected_ids)


def _validate(ballot, manifest, expected, n):
    check(set(ballot) == {"manifest", "round", "reviewer", "votes"}, "听审票字段不符")
    check(
        ballot["manifest"] == manifest and integer(ballot["round"], 1, 2) == n,
        "听审票清单或轮次不符",
    )
    key(ballot["reviewer"])
    check(
        isinstance(ballot["votes"], dict)
        and set(ballot["votes"]) == expected
        and all(type(v) is bool for v in ballot["votes"].values()),
        "请逐一记录每句和每个选中读法的试听结果",
    )
    return all(ballot["votes"].values())


def _first(folder, manifest, expected):
    prior = folder / "round-1.json"
    check(prior.is_file() and not prior.is_symlink(), "缺少首轮听审")
    first, sha = _read(prior)
    check(_validate(first, manifest, expected, 1), "首轮未通过，请另建目录重新预听")
    return first, sha


def review(folder, ballot):
    folder = Path(folder)
    manifest = ballot["manifest"]
    expected, _, _ = _audio(folder, manifest)
    n = integer(ballot["round"], 1, 2)
    passed = _validate(ballot, manifest, expected, n)
    if n == 2:
        _, first_sha = _first(folder, manifest, expected)
        ballot = dict(ballot, previous_sha256=first_sha)
    elif (folder / "round-2.json").exists() and not (folder / "round-1.json").exists():
        raise ValueError("不能补写已经存在次轮的首轮记录")
    path = folder / f"round-{n}.json"
    emit(path, ballot)
    return {
        "round": n,
        "passed": passed,
        "receipt": digest(path),
        "independent_acceptance": False,
    }


def status(folder, manifest):
    """Recheck both recorded ballots and sample positions. Never sign a listening result."""
    folder = Path(folder)
    expected, positions, total = _audio(folder, manifest)
    records = []
    issues = []
    failures = set()
    reviewers = []
    bound = False
    for n in (1, 2):
        path = folder / f"round-{n}.json"
        if not path.exists() and not path.is_symlink():
            issues.append(f"缺少第 {n} 轮记录")
            continue
        ballot, sha = _read(path)
        if n == 2:
            check(records and records[0]["passed"], "首轮缺失或未通过")
            if "previous_sha256" not in ballot:
                issues.append("旧次轮记录未绑定首轮摘要")
            else:
                check(
                    ballot.pop("previous_sha256") == records[0]["receipt"],
                    "首轮记录已变化",
                )
                bound = True
        passed = _validate(ballot, manifest, expected, n)
        if not passed:
            issues.append(f"第 {n} 轮存在复听项")
            failures.update(k for k, v in ballot["votes"].items() if not v)
        reviewers.append(_label(ballot["reviewer"]))
        records.append({"round": n, "receipt": sha, "passed": passed})
    if total < 30:
        issues.append("已选术语不足 30 个")
    if len(records) == 2 and len(set(reviewers)) < 2:
        issues.append("两轮听审代号相同，不能证明有不同听审人")
    return {
        "manifest": manifest,
        "rounds": records,
        "first_bound": bound,
        "unique_selected_terms": total,
        "locations": positions,
        "distinct_reviewer_codes": len(set(reviewers)),
        "files_per_round": len(expected),
        "relisten": sorted(failures),
        "affected_locations": [
            p for p in positions if failures.intersection({p["clip"], p["sentence"]})
        ],
        "issues": issues,
        "independent_acceptance": False,
        "audio_checked_by_human": None,
    }
