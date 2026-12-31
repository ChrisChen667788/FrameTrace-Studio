"""Local, read-only power lesson operations. All results remain review drafts."""

import struct
import wave
import zipfile
import zlib
from copy import deepcopy
from json import dumps

from PIL import Image

from ..advisor.cases_core import digest, need
from ..advisor.cases_power import ACTIONS
from .clock import chapters, streams
from .common import artifact, png
from .delivery import compare, handoff
from .edit import edit, undo
from .energy import balance, origins, story, stress
from .heat import heat

OPS = {
    31: origins,
    32: balance,
    33: stress,
    34: story,
    35: heat,
    36: chapters,
    37: streams,
    38: edit,
    39: compare,
    40: handoff,
}


def run(n: int, data: dict) -> dict:
    need(type(n) is int and n in OPS and type(data) is dict, "未找到对应的电力课件操作")
    try:
        need(
            len(dumps(data, ensure_ascii=False, allow_nan=False).encode()) <= 8_000_000,
            "输入过大，请拆分复核窗口",
        )
        result = (undo if n == 38 and "undo" in data else OPS[n])(data)
        result.setdefault("issues", [])
        result.setdefault("state", "review")
        result["independent_acceptance"] = False
        return result
    except (
        KeyError,
        AttributeError,
        IndexError,
        TypeError,
        StopIteration,
        RuntimeError,
        ArithmeticError,
        zipfile.BadZipFile,
        zlib.error,
        wave.Error,
        struct.error,
        OSError,
        EOFError,
        Image.DecompressionBombError,
    ) as e:
        raise ValueError("数据不完整、引用缺失或材料损坏") from e


def examples() -> dict[int, dict]:
    identity = {"site": "园区甲", "date": "2026-07-01"}
    claims = []
    sources = []
    for i, site in enumerate(("园区甲", "园区乙"), 1):
        key = f"M{i}"
        src = {
            "id": key,
            "site": site,
            "date": identity["date"],
            "kind": "assumed",
            "metric": "净用电量",
            "unit": "MWh",
            "value": 90 + i,
            "quote": f"教学假设，净用电量 {90 + i} MWh。",
            "auditor": "R01",
            "page": i,
            "line": 3,
        }
        sources.append(src)
        claims.append(
            {
                "id": f"S{i}",
                "source": key,
                "pinned": digest(src),
                **{k: src[k] for k in ("site", "date", "kind", "metric", "unit")},
            }
        )
    sheet = {
        "meter": {**identity, "basis": "net", "unit": "MWh", "load": "95.5"},
        "plans": [
            {**identity, "id": "P1", "unit": "MWh", "planned": "44.25"},
            {**identity, "id": "P2", "unit": "MWh", "planned": 40},
        ],
        "deals": [
            {**identity, "id": "D1", "plan": "P1", "unit": "kWh", "filled": 44250},
            {**identity, "id": "D2", "plan": "P2", "unit": "MWh", "filled": 30},
        ],
    }
    model = {
        "heat_kw": 20,
        "cold_in_c": 30,
        "hot_in_c": 95,
        "cold_kw_k": 2,
        "hot_kw_k": 2,
        "steady": True,
    }
    timelist = [
        {
            "id": f"C{i}",
            "rate": s,
            "samples": s + 13,
            "cues": [
                {
                    "start": 0,
                    "end": s,
                    "zh": "核对净用电量",
                    "en": "Check net consumption",
                    "words": [{"word": "核对", "start": 0, "end": s // 3}],
                }
            ],
        }
        for i, s in enumerate((44100, 48000), 1)
    ]
    tracks = []
    for i in range(8):
        clips = [
            {
                "id": f"t{i}c{n}",
                "at": 50 * n,
                "duration": 50,
                "in": 8,
                "source_frames": 120,
                "speed": "1/2" if i == 2 else "1",
                "dissolve": 6 if n else 0,
                "keys": [],
            }
            for n in range(2)
        ]
        tracks.append(
            {
                "id": f"t{i}",
                "parent": "t0" if i == 2 else None,
                "locked": i == 7,
                "locks": [],
                "clips": clips,
            }
        )

    def block(color):
        return artifact(
            "frame.png", "image/png", png(Image.new("RGB", (16, 9), color))
        )["base64"]

    black = block((0, 0, 0))
    red = block((217, 42, 0))
    grants = {
        "id": "demo-only",
        "site": identity["site"],
        "scopes": ["内部演练"],
        "until": "2026-12-31",
        "revoked": False,
    }
    return {
        31: {"sources": sources, "shots": claims},
        32: sheet,
        33: {
            "unit": "CNY/MWh",
            "budget_cny": 900,
            "forecast": 300,
            "step_mwh": "0.5",
            "scenarios": [
                {"id": "base", "price": 320, "exposure": "51.25", "unit": "MWh"},
                {"id": "high", "price": 365, "exposure": 21250, "unit": "kWh"},
            ],
        },
        34: {**deepcopy(ACTIONS["power_story"]["example"]), "engine": "local"},
        35: {
            "project": "EX-1",
            "source": model,
            "next_cold_kw_k": 4,
            "action": "apply",
            "locked": ["S1.frame", "S1.voice"],
            "courses": [
                {"id": k, "adopt": k != "B", "original": digest(model)} for k in "ABC"
            ],
        },
        36: {"fps": "30000/1001", "chapters": timelist},
        37: {
            **deepcopy(ACTIONS["power_sync"]["example"]),
            "fps": 30,
            "chapters": [{"id": "C1", "frames": 15}, {"id": "C2", "frames": 15}],
            "seeks": [1, 22, 15],
        },
        38: {
            "document": {"frames": 240, "fps": 30, "rate": 48000, "tracks": tracks},
            "probe": 20,
            "operations": [
                {
                    "kind": "trim",
                    "track": "t0",
                    "clip": "t0c0",
                    "delta": 5,
                    "ripple": True,
                },
                {
                    "kind": "key",
                    "track": "t2",
                    "clip": "t2c0",
                    "frame": 10,
                    "value": 50,
                    "curve": "ease",
                },
            ],
        },
        39: {
            "source": [black] * 3,
            "patch": [black, red, black],
            "rebuild": [{"frame": 1, "rect": [0, 0, 16, 9], "rgb": [217, 42, 0]}],
            "edits": [[1, 2]],
            "fps": 30,
            "codec": "lossless",
            "transform": {"input": "sRGB", "output": "sRGB", "intent": "原色比对"},
        },
        40: {
            "mode": "build",
            "site": identity["site"],
            "title": "电力口径练习",
            "use": "内部演练",
            "as_of": "2026-07-03",
            "chapters": [
                {
                    "id": "C1",
                    "title": "购电敞口",
                    "sheet": deepcopy(sheet),
                    "source": "演示表，第 1 页",
                    "grant": grants,
                }
            ],
        },
    }
