"""Offline review operations for anonymized data. No outbound or provider calls."""

import base64
import copy

from ..advisor.cases_core import digest, need
from .core import bounded, code
from .course import course, reopen
from .history import recover_events
from .ledger import orders
from .roles import business_day, clarify, permissions, replay
from .scan import KINDS, scan
from .source import locate

HANDLERS = {
    41: locate,
    42: permissions,
    43: replay,
    44: business_day,
    45: clarify,
    46: orders,
    47: recover_events,
    48: course,
    49: scan,
    50: reopen,
}


def run(n: int, data: dict) -> dict:
    """All policy decisions are previews. Do not use as authorization or signoff."""
    need(
        type(n) is int and n in HANDLERS and type(data) is dict,
        "请指定 41–50 和 JSON 对象",
    )
    try:
        bounded(data)
        result = HANDLERS[n](data)
        return {
            **result,
            "mode": "local_rehearsal",
            "independent_acceptance": False,
            "notice": "本机脱敏演练，未核验真实身份、授权或业务回执",
        }
    except (
        KeyError,
        TypeError,
        IndexError,
        AttributeError,
        OverflowError,
        RecursionError,
        UnicodeError,
    ) as exc:
        raise ValueError("输入字段缺失或格式错误") from exc


def examples() -> dict[int, dict]:
    at = "2024-03-02T00:03:00+08:00"
    earlier = "2024-03-02T00:02:00+08:00"
    window = {"from": "2024-01-01T00:00:00+08:00", "until": "2025-01-01T00:00:00+08:00"}
    doc = {
        "customer": "C",
        "source": "SRC",
        "revision": "r3",
        "sha256": code(b"sample"),
    }
    scope = {
        "tenant": "T",
        "project": "P",
        "actor": "U",
        "role": "teacher",
        "revision": 2,
    }
    grant = {
        **scope,
        **window,
        "operations": ["read", "submit", "download", "audit", "play"],
        "revoked": False,
        "online": True,
    }
    req = {"scope": scope, "grant": grant, "at": at}
    obj = {"customer": "C", "bill": "B", "card": "K"}
    reserve = {
        "kind": "reserve",
        "event": "E1",
        "request": "R1",
        "resource": "sheet1",
        "amount": 120,
        "payload": digest(["bill", 1]),
    }
    turn = {"session": "S", "context": "CTX", "turn": 2}
    role = {
        "role": "student",
        "at": at,
        "fps": 25,
        "reveal_frame": 100,
        "questions": [
            {
                "id": "Q1",
                "prompt": "回执到达前应展示什么状态？",
                "options": [
                    {"id": "A", "label": "待确认"},
                    {"id": "B", "label": "已受理"},
                ],
                "answer": "A",
                "basis": "以回执可见时点为准",
            }
        ],
        "voices": {
            "narrator": {
                "voice": "V1",
                "approved": True,
                "until": window["until"],
                "pronunciation": {"回执": "huí zhí"},
            }
        },
        "cues": [
            {
                "id": "L1",
                "question": "Q1",
                "speaker": "narrator",
                "voice": "V1",
                "kind": "prompt",
                "start": 0,
                "end": 75,
            }
        ],
    }
    materials = []
    for k in KINDS:
        raw = {
            "attachment": b'{"sheet":"Q1"}',
            "caption": b"00:00:00.000 Q1",
            "filename": b"Q1.txt",
        }.get(k, b"illustration")
        entry = {"kind": k, "data": base64.b64encode(raw).decode()}
        if raw == b"illustration":
            entry.update(source_sha=code(raw), readout=["公开练习"])
        materials.append(entry)
    samples = {
        41: {
            "document": {**doc, "until": window["until"]},
            "at": at,
            "lines": [
                {
                    "id": "L1",
                    "page": 1,
                    "box": [0.1, 0.2, 0.8, 0.3],
                    "pdf": "示例 2000",
                    "ocr": "示例 2900",
                    "confidence": 0.91,
                }
            ],
            "citations": [
                {**doc, "id": "A1", "line": "示例 2000", "page": 1, "frame": 35}
            ],
        },
        42: {
            **req,
            "operation": "download",
            "rules": [
                {
                    **window,
                    "id": "R",
                    "roles": ["teacher"],
                    "approved": True,
                    "priority": 1,
                    "group": "R1",
                    "step": "核对回执可见时间",
                }
            ],
        },
        43: {
            "at": at,
            "times": [earlier, at],
            "ticket": "Q7",
            "role": "desk",
            "events": [
                {
                    "id": "E1",
                    "ticket": "Q7",
                    "roles": ["desk"],
                    "occurred": "2024-03-01T23:58:00+08:00",
                    "visible": at,
                    "state": "已受理",
                }
            ],
        },
        44: {
            "at": at,
            "institution": "I",
            "revision": "r1",
            "calendar": {
                "institution": "I",
                "revision": "r1",
                "approved": True,
                "zone": "Asia/Shanghai",
                "rollover": "03:00",
                "open": ["2024-03-02"],
                "closed": [],
                "since": "2024-01-01",
                "through": "2024-12-31",
            },
        },
        45: {
            **obj,
            "intents": ["period"],
            "plans": [
                {**obj, "id": "K1", "prior": "consulted"},
                {**obj, "id": "K2", "prior": "none"},
            ],
        },
        46: {
            **req,
            "cap": 500,
            "slots": 2,
            "events": [
                reserve,
                dict(reserve),
                {"kind": "uncertain", "event": "E2", "request": "R1"},
                {"kind": "query", "event": "E3", "request": "R1"},
            ],
        },
        47: {
            **turn,
            "live": True,
            "pages": [
                {
                    "cursor": None,
                    "next": None,
                    "events": [
                        {
                            **turn,
                            "id": "E1",
                            "kind": "candidate",
                            "version": 1,
                            "asset": code(b"candidate"),
                        }
                    ],
                }
            ],
        },
        48: role,
        49: {"private": ["内部密语"], "items": materials},
        50: {
            "at": at,
            "scope": {**scope, "role": "student"},
            "grant": {**grant, "role": "student"},
            "source": role,
        },
    }
    return {k: copy.deepcopy(v) for k, v in samples.items()}
