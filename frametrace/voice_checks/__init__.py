"""Bounded offline operators for voice handoff. No synthesis or model calls."""

import base64
import io
import json
import struct
import wave

from ..advisor.cases_core import digest, need
from ..power_review.common import sha256, wave_data
from .alignment import alignment, terms
from .rights import RATE, alternatives, inspect, license_check, revoke
from .signals import decoders, quality, score, splice

OPS = {
    113: inspect,
    114: lambda d: inspect(d, True),
    115: license_check,
    116: terms,
    117: alignment,
    118: splice,
    119: alternatives,
    120: revoke,
    129: quality,
    135: decoders,
    174: score,
}


def run(n: int, data: dict) -> dict:
    need(type(n) is int and n in OPS and type(data) is dict, "未知语音操作")
    try:
        need(
            len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode())
            <= 8_000_000,
            "请按句拆分材料",
        )
        out = OPS[n](data)
        out.setdefault("issues", [])
        out.setdefault("state", "review")
        out["independent_acceptance"] = False
        return out
    except (
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        ArithmeticError,
        EOFError,
        struct.error,
        wave.Error,
        RecursionError,
    ) as exc:
        raise ValueError("请核对字段、音频或引用完整性") from exc


def _fixture(n, stereo=False):
    # Short PCM steps solely for testing indexing. Never claimed as speech.
    raw = b"\x00\x00" * (n // 2) + b"\x08\x04" * (n - n // 2)
    if not stereo:
        return wave_data(raw, RATE)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(raw[i : i + 2] * 2 for i in range(0, len(raw), 2)))
    return buf.getvalue()


def _b64(raw):
    return base64.b64encode(raw).decode()


def examples() -> dict[int, dict]:
    def assets(extra=False):
        line = "信号测试"
        takes = []
        for n, length in enumerate((1400, 2100, 1500) if extra else (1400, 1500)):
            raw = _fixture(length)
            takes.append(
                {
                    "id": f"T{n}",
                    "speaker": "Demo",
                    "grant": "G",
                    "batch": f"B{n}",
                    "line": "L1",
                    "script_hash": digest(line),
                    "file_hash": sha256(raw),
                    "wave": _b64(raw),
                }
            )
        return {
            "site": "p",
            "use": "fixture",
            "as_of": "2026-12-01",
            "grants": [
                {
                    "id": "G",
                    "speaker": "Demo",
                    "owner": "Owner",
                    "sites": ["p"],
                    "uses": ["fixture"],
                    "start": "2026-01-01",
                    "until": "2026-12-31",
                    "revoked": False,
                    "evidence": digest("fixture"),
                }
            ],
            "takes": takes,
        }

    def mix():
        return {
            "assets": assets(),
            "cues": [
                {
                    "id": "L1",
                    "line": "信号测试",
                    "start": 0,
                    "end": 1600,
                    "original": "T0",
                    "candidates": ["T1"],
                    "choose": "T1",
                }
            ],
        }

    proof = digest("信号测试")
    return {
        113: mix(),
        114: {**mix(), "selection": [700, 1200]},
        115: assets(),
        116: {
            "industry": "mining",
            "lines": [{"id": "L1", "script": "CaF₂ 质量分数 95.5%，流量 40 t/h。"}],
            "overrides": [],
        },
        117: {
            "fps": "30000/1001",
            "samples": 48000,
            "anchors": [{"word_index": 0, "sample": 4800}],
            "segments": [
                {
                    "words": [
                        {
                            "word": "净用电量",
                            "start": "0.12",
                            "end": "0.48",
                            "object": "meter",
                        },
                        {
                            "word": "核对",
                            "start": "0.6",
                            "end": "0.8",
                            "probability": "0.85",
                        },
                    ]
                }
            ],
        },
        118: {
            "original": _b64(_fixture(3000, True)),
            "patches": [
                {"start": 1000, "end": 2000, "wave": _b64(_fixture(1000, True))}
            ],
        },
        119: {
            "fps": 30,
            "frames": 1,
            "handles": 2,
            "next_start": 1,
            "line": "信号测试",
            "assets": assets(True),
            "original": "T0",
            "pickup": "T1",
            "retake": "T2",
        },
        120: {
            "speaker": "S",
            "effective_at": "2026-01-01",
            "projects": [
                {
                    "id": p,
                    "uses": [
                        {
                            "id": "L1",
                            "speaker": "S",
                            "grant": "G",
                            "file": digest(p + "voice"),
                            "review": True,
                        }
                    ],
                    "exports": [
                        {
                            "id": "V",
                            "file": digest(p + "video"),
                            "depends": ["L1"],
                            "frozen": False,
                        }
                    ],
                }
                for p in ("A", "B")
            ],
        },
        129: {
            "wave": _b64(_fixture(3200)),
            "fps": 30,
            "tolerance": 1,
            "segments": [
                {
                    "id": "L1",
                    "start": 0,
                    "end": 3200,
                    "subtitle_frame": 1,
                    "mouth_frame": 1,
                }
            ],
        },
        135: {
            "fps": 30,
            "rate": 48000,
            "expected": [{"id": "c1", "end_frame": 450, "cue": "one"}],
            "decoders": [
                {
                    "id": k,
                    "engine": "fixture" + k,
                    "version": "demo",
                    "chapters": [
                        {
                            "id": "c1",
                            "video_end_frame": 450,
                            "subtitle_end_ms": 15000,
                            "cue": "one",
                            "audio_end_sample": 720000,
                        }
                    ],
                }
                for k in ("a", "b")
            ],
        },
        174: {
            "script_hash": proof,
            "lexicon_hash": digest("lex"),
            "candidates": [
                {
                    "id": k,
                    "script_hash": proof,
                    "lexicon_hash": digest("lex"),
                    "minute_cents": 0,
                    "license": "test",
                    "wave": _b64(_fixture(i)),
                }
                for k, i in [("left", 1400), ("right", 1500)]
            ],
            "blind_ids": [
                {"id": "A", "candidate": "right"},
                {"id": "B", "candidate": "left"},
            ],
            "reviews": [],
        },
    }
