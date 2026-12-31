"""Offline editorial operations 51–60. Never dispatch models or issue acceptance."""

import wave
from copy import deepcopy
from json import dumps

from PIL import Image, ImageDraw

from ..advisor.datafilm import ACTIONS, SCOPE, check, digest
from ..art_review.scene import PROVIDERS, preview, unbox
from ..power_review.common import sha256
from .audit import boundary, retrieve, route_pin, trace
from .charts import checkpoints, gauge, matrix
from .comparison import freeze, paired
from .sources import concept, sources
from .tracks import storyboard

OPS = {
    51: sources,
    52: concept,
    53: checkpoints,
    54: matrix,
    55: gauge,
    56: paired,
    57: trace,
    58: retrieve,
    59: boundary,
    60: storyboard,
}


def run(n: int, data: dict) -> dict:
    check(type(n) is int and n in OPS and type(data) is dict, "未知数据片操作")
    try:
        check(
            len(
                dumps(
                    data, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                ).encode()
            )
            <= (32 * 1024**2 if n == 60 else 8_000_000),
            "输入过大，请按片段复核",
        )
        result = OPS[n](data)
        issues = result.setdefault("issues", [])
        result["state"] = "blocked" if issues else "review"
        result["independent_acceptance"] = False
        return result
    except (
        KeyError,
        TypeError,
        AttributeError,
        IndexError,
        ArithmeticError,
        RecursionError,
        StopIteration,
        wave.Error,
        EOFError,
        OSError,
        Image.DecompressionBombError,
    ) as exc:
        raise ValueError("核对条目、类型、时序与材料完整性") from exc


def _base(k):
    return deepcopy(ACTIONS["film_" + k]["example"])


def _demo_images():
    # Locally drawn color patches only. They are not sent to any provider.
    im = Image.new("RGB", (224, 128), "#132234")
    draw = ImageDraw.Draw(im)
    draw.ellipse((10, 40, 52, 82), fill="#4ed3ba")
    reference = preview(im)
    scene = {
        "task": "示例",
        "camera": "正视",
        "constraints": "冻结左侧标记",
        "width": 224,
        "height": 128,
        "protected": [[0, 0, 60, 128]],
        "prompt": "白板底图，保留技术标记。",
        "reference": reference,
    }
    result = {
        **_base("shortlist"),
        "evidence": {f"R{i}": digest(i) for i in range(1, 4)},
        "scene": scene,
        "approval": {"sha256": sha256(unbox(reference)[1]), "licensed": True},
        "cap_fen": 0,
        "variants": {},
        "ballot": None,
    }
    contract = concept(result)["contract"]
    for i, p in enumerate(PROVIDERS):
        draw.rectangle((84, 20 + i * 30, 172, 38 + i * 30), fill="#788de1")
        url = preview(im)
        result["variants"][p] = {
            "contract": contract,
            "used_fen": 0,
            "cap_fen": 0,
            "version": "本机色块样例",
            "image": url,
            "sha256": sha256(unbox(url)[1]),
            "licensed": True,
        }
    return result


def _example_pair():
    case = {
        "id": "Q1",
        "kind": "film",
        "axis": "C01",
        "mapping": digest(["opaque", "1"]),
        "brief": digest("fixture"),
        "cap_fen": 0,
        "cap_s": 20,
    }
    for s in ("left", "right"):
        case[s] = {
            "id": "Q1",
            "brief": case["brief"],
            "sha256": digest(s),
            "duration_ms": 12000,
            "labor_s": 15,
            "licensed": True,
            "status": "ok",
            "masked": True,
            "fees_fen": [0],
            "ms": 230,
            "actor": "operator-" + s,
        }
    case["pin"] = freeze(case)
    case["ballots"] = [
        {
            "judge": j,
            "independent": True,
            "blind": True,
            "pick": "tie",
            "pin": case["pin"],
            "left": [[0, 11000]],
            "right": [[0, 12000]],
        }
        for j in ("J01", "J02")
    ]
    return {"cases": [case], "axes": ["C01"], "min_votes": 2}


def examples() -> dict[int, dict]:
    original = _base("sources")
    metric = original["metrics"][0]
    metric.update(denominator_pointer="/population", denominator=10)
    metric["evidence"]["boundary"] = "演示题，不含外部样本"
    source = original["documents"]["run"]
    source.update(version="v1", published="2026-07-01", population=10)
    original.update(approved={"count": digest([metric, source])}, audience="评审")
    runs = []
    for i, status in enumerate(("failed", "ok", "truncated")):
        t = i * 1000
        runs.append(
            {
                "id": f"r{i}",
                "request": f"q{i // 2}",
                "scope": SCOPE.copy(),
                "queued_ms": t,
                "start_ms": t + 20,
                "first_ms": t + 120,
                "end_ms": t + 820,
                "tokens": 12,
                "status": status,
            }
        )
    jobs = [
        {
            "id": "job",
            "tool": "render",
            "lane": "production",
            "inputs": {"frames": 120, "fps": 24},
        }
    ]
    events = _base("trace")["events"]
    for i, e in enumerate(events):
        e["ms"] = i * 100
        if e["kind"] == "fail":
            e.update(fee_fen=0, labor_s=1, fault="interrupted")
        elif e["kind"] == "success":
            e.update(fee_fen=0, labor_s=1, output=digest("fixture"), duration_ms=5000)
    body = "本例的判分覆盖率为九成。"
    rag = {
        "permitted": ["D1"],
        "corpus": [{"id": "D1", "body": body, "vector": [1, 0]}],
        "terms": ["覆盖率"],
        "vector": [1, 0],
        "manual": ["D1"],
        "algorithm": "keyword",
        "claims": [
            {
                "id": "A",
                "support": ["D1"],
                "anchors": [
                    {
                        "document": "D1",
                        "version": digest(body),
                        "start": 0,
                        "end": len(body),
                    }
                ],
            }
        ],
    }
    policy = {
        "tenant": "demo",
        "revision": "R1",
        "network": False,
        "egress": False,
        "offline": True,
        "observation": "O1",
    }
    components = {
        k: {"id": k, "zone": "local", "tenant": "demo", "endpoint": digest(k)}
        for k in ("A", "B")
    }
    asset = {
        "id": "m",
        "kind": "text",
        "base64": "ZGVtbw==",
        "sensitive": True,
        "tenant": "demo",
    }
    route = {
        "id": "m",
        "path": ["A", "B"],
        "permission": route_pin(asset, components, ["A", "B"], policy),
    }
    spec = _base("storyboard")
    for i, t in enumerate(spec["topics"]):
        t.update(evidence=f"R{i + 1}", characters=12 + i)
    return {
        51: original,
        52: _demo_images(),
        53: {
            **_base("checkpoints"),
            "format": "svg",
            "fps": 24,
            "points": [[0, 1.8], [3, 1.5], [6, None], [11, 0.9], [40, 1.2]],
        },
        54: {
            "samples": [
                {"id": f"Q{i + 1}", "correct": i < 8 if i < 9 else None, "replay": None}
                for i in range(10)
            ],
            "edit": None,
        },
        55: {"baseline": deepcopy(runs[1:2]), "stream": runs, "basis": "wall"},
        56: _example_pair(),
        57: {"jobs": jobs, "events": events, "stop_diagnostics": False},
        58: rag,
        59: {
            "materials": [asset],
            "components": list(components.values()),
            "routes": [route],
            "policy": policy,
        },
        60: {
            "goal": "解释样例数据",
            "audience": "技术评审",
            "spec": spec,
            "dialogue": {"sha256": digest("voice"), "ranges": [[48, 212], [250, 350]]},
            "music": None,
            "required": False,
            "profiles": [
                {"id": "wide", "max_frames": 600, "required": ["subtitle"]},
                {
                    "id": "short",
                    "max_frames": 120,
                    "required": ["subtitle", "portrait"],
                },
            ],
            "selected": "wide",
            "available": ["subtitle"],
        },
    }
