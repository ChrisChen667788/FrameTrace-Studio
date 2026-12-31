"""Small offline diagnostics. No account, licence, or listening review is inferred."""

import base64
from copy import deepcopy

from PIL import Image

from ..advisor.datafilm import digest
from ..art_review.scene import WEIGHTS
from ..power_review.common import png, sha256
from ..voice_checks import examples as voices
from .source import encode


def b64(b):
    return base64.b64encode(b).decode()


def plate(step):
    im = Image.new("RGB", (48, 27), (31, 44, 61))
    im.paste((53, 195, 146), (6, 6, 16, 19))
    im.paste((70 + step * 11, 80, 130), (24, 6, 43, 19))
    return png(im)


def examples():
    asset = b64(plate(0))
    protect = [6, 6, 16, 19]
    brief = "设备保持原样，调整环境亮度"
    task = digest([brief, sha256(plate(0)), protect])
    curves = {
        "x": [10, 24, 56, 96],
        "y": [8, 15, 15, 8],
        "time": [0, 0.15, 0.78, 1],
        "focal": [30, 35, 44, 50],
    }
    shot = {
        "id": "C001",
        "frames": 24,
        "objects": [
            {"id": "pump", "color": "#1876fe", "state": "off"},
            {"id": "line", "color": "#ef357a", "state": "empty"},
        ],
        "path": ["pump", "line"],
        "trigger": "初始化",
        "curve": curves,
        "subject": "pump",
        "side": 1,
        "fact": "K",
        "highlight": "rpm",
        "label": "示意转速",
        "asset": "pump.v2",
        "landing": {"frame": 23, "x": 96, "y": 8, "subject": "pump"},
    }
    nextshot = deepcopy(shot)
    nextshot.update(id="C002", trigger="按下启动键")
    nextshot["objects"][0]["state"] = "on"
    nextshot["curve"]["x"] = [96, 103, 90, 64]
    nextshot["landing"].update(frame=47, x=64)
    batch = voices()[113]
    batch["cues"][0]["end"] = 48000
    limits = {
        "vram_free_mb": 2048,
        "vram_peak_mb": 800,
        "vram_reserve_mb": 200,
        "free_bytes": 9000000,
        "reserve_bytes": 200000,
        "output_bytes": 800000,
        "encode_fps": 24,
    }
    proxy = {
        "angle": "0",
        "audio": "test",
        "camera": "C001",
        "first": "P0",
        "last": "P1",
        "profile": "SDR-709",
        "fps": "24",
        "objects": [
            {
                "id": "K",
                "frame": 5,
                "src": "A",
                "dst": "B",
                "unit": "kW",
                "value": 23,
                "permission": "fixture",
            }
        ],
        "png": asset,
    }
    recipe = {
        "id": "C001",
        "fact": "K1",
        "source": "S1",
        "model": "m1",
        "mask": "v1",
        "engine": "p1",
        "samples": "4",
        "camera": "C1",
        "window": "0-24",
        "line": "示意",
        "audio": "A1",
        "words": "2-4",
        "font": "F1",
        "template": "T1",
    }
    second = {**recipe, "id": "C002", "camera": "C2"}
    caption = "测试信号"
    data = {
        "plate": plate(0),
        "native": encode(recipe),
        "license": "诊断材料，仅本地复核".encode(),
        "captions": "1\n00:00:00,000 --> 00:00:01,000\n测试信号\n".encode(),
        "review": encode(
            {
                "listened": False,
                "movie": "diagnostic",
                "revision": "v2",
                "script": digest([caption, 1]),
            }
        ),
    }
    return {
        61: {
            "subject": "pump",
            "fps": "24",
            "facts": [
                {
                    "id": "K",
                    "object": "pump",
                    "field": "rpm",
                    "label": "示意转速",
                    "approved": True,
                }
            ],
            "shots": [shot, nextshot],
        },
        62: {
            "base": asset,
            "protect": protect,
            "brief": brief,
            "budget": 30,
            "copy": {
                "title": "设备检查",
                "metric": "3 项",
                "caption": "离线示例",
                "category": "fixture",
            },
            "candidates": [
                {
                    "id": k,
                    "provider": p,
                    "task": task,
                    "cents": 8,
                    "licensed": True,
                    "image": b64(plate(i)),
                    "ratings": {a: 80 + i for a in WEIGHTS},
                }
                for i, (k, p) in enumerate(
                    zip("ABC", ("minimax", "codex", "seedream")), 1
                )
            ],
        },
        63: {
            "batches": [batch],
            "fps": "24",
            "terms": {"信号": "信号"},
            "en": {"L1": "Signal check"},
            "timing": {
                k: {"granularity": "sentence", "marks": []} for k in ("T0", "T1")
            },
        },
        64: {
            "source": "forced",
            "fps": "24",
            "hz": 48000,
            "frames": 60,
            "words": [
                {
                    "id": "w1",
                    "word": "阀",
                    "event": "open",
                    "native": 23000,
                    "forced": 24000,
                    "manual": 24001,
                    "action": 12,
                },
                {
                    "id": "w2",
                    "word": "阀",
                    "event": "close",
                    "native": 72000,
                    "forced": 72110,
                    "manual": 72000,
                    "action": 36,
                },
            ],
        },
        65: {
            "plate": asset,
            "frames": 12,
            "revision": "r1",
            "budget_micros": 60,
            "locked": False,
            "nodes": [
                {
                    "id": "node-a",
                    "limits": limits,
                    "readonly": False,
                    "capacity": 2,
                    "pending": 0,
                    "micros_per_frame": 4,
                    "disconnect": 2,
                },
                {
                    "id": "node-b",
                    "limits": deepcopy(limits),
                    "readonly": False,
                    "capacity": 1,
                    "pending": 0,
                    "micros_per_frame": 5,
                },
            ],
        },
        66: {
            "proxy": proxy,
            "return": {
                **deepcopy(proxy),
                "kind": "master",
                "transform": "709",
                "png": b64(plate(1)),
            },
            "target": "SDR-709",
            "locks": {"equipment": protect},
            "chart": [{"box": [24, 6, 43, 19], "rgb": [81, 80, 130]}],
            "tolerance": 1,
        },
        67: {
            "actor": "editor",
            "before": [recipe, second],
            "after": [{**recipe, "line": "修订"}, deepcopy(second)],
            "locks": [],
            "rights": {
                k: {"read": ["editor"], "write": ["editor"]}
                for k in ("model", "camera", "voice", "knowledge")
            },
        },
        68: {
            "reference": asset,
            "count": 6,
            "frames": [b64(plate(i)) for i in range(6)],
            "protect": protect,
            "cuts": [0, 3],
            "events": [{"id": "startup", "start": 1, "end": 4}],
            "motion": True,
            "position": 0,
            "revisit": asset,
        },
        69: {
            "file": "diagnostic",
            "mix_pcm_sha256": "",
            "contract": {
                "width": 96,
                "height": 54,
                "codec": "mpeg4",
                "fps": "24",
                "frames": 24,
                "channels": 2,
                "sample_rate": 48000,
                "silent": False,
                "lufs": -26,
                "dbtp": -1,
                "tail_ms": 40,
            },
        },
        70: {
            "previous": "v1",
            "revision": "v2",
            "draft": True,
            "shots": [
                dict(
                    id="C001",
                    caption=caption,
                    page=1,
                    movie="diagnostic",
                    pins={
                        **{k: sha256(v) for k, v in data.items()},
                        "movie": "diagnostic",
                    },
                    **{k: b64(v) for k, v in data.items()},
                )
            ],
        },
    }
