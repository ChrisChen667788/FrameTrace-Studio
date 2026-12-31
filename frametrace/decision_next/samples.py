"""Editable synthetic examples without account, customer or media data."""


def examples():
    common = {
        "user": "演示员",
        "project": "电力示范",
        "stage": "图解",
        "evidence": "线稿",
        "task": "入口",
    }
    grant = {
        "tenant": "本地",
        "project": "示范",
        "recipient": "审片组",
        "role": "reviewer",
        "epoch": 2,
    }
    version = {"rule": "r1", "retrieval": "s1", "jev": "j1", "human": "h1"}
    config = {"theme": "dark", "locale": "zh", "schema": 1}
    dep = "font@" + "1" * 64
    return {
        81: {
            "endpoint": "local",
            "events": [
                dict(endpoint="local", op=op, **payload)
                for op, payload in [
                    ("test", {"network": True, "business": True}),
                    ("enqueue", {"order": "a"}),
                    ("disable", {"reason": "检修"}),
                    ("query", {"order": "a"}),
                    ("return", {"order": "a"}),
                    ("test", {"network": True, "business": True}),
                    ("resume", {"manual": True}),
                ]
            ],
        },
        82: {
            "query": common.copy(),
            "ranking": ["A", "B"],
            "feedback": [dict(common, candidate="B", reason="prefer")],
        },
        83: {
            "query": common.copy(),
            "ranking": ["A", "B"],
            "feedback": [dict(common, candidate="A", reason="style")],
        },
        84: {
            "project": "模型",
            "events": [
                {
                    "id": "选型",
                    "action": "prefer",
                    "tasks": ["镜头07"],
                    "revision": 3,
                    "before": "A",
                    "after": "B",
                },
                {"id": "复原", "action": "undo", "target": "选型"},
            ],
        },
        85: {
            "terms": [
                {
                    "id": "flow",
                    "full": "体积流量",
                    "aliases": ["Q"],
                    "zh": "体积流量",
                    "en": "volume flow",
                    "phonetic": "tǐ jī liú liàng",
                    "brand": False,
                }
            ],
            "sentences": [{"locale": "zh", "parts": ["核对", {"alias": "Q"}]}],
        },
        86: {
            "host": 3,
            "permissions": ["read"],
            "epoch": 2,
            "previous": ["basic"],
            "plugins": [
                {
                    "id": "renderer",
                    "requires": [],
                    "aliases": ["重绘"],
                    "permissions": ["read"],
                    "epoch": 2,
                    "min": 2,
                    "max": 4,
                }
            ],
        },
        87: {
            "grants": [
                dict(
                    grant,
                    id="G",
                    channels=["file"],
                    operations=["read"],
                    fields=["title"],
                    revoked=False,
                )
            ],
            "requests": [
                dict(
                    grant,
                    channel="file",
                    op="read",
                    grant="G",
                    data={"title": "审片", "summary": "草稿"},
                )
            ],
        },
        88: {
            "host": 2,
            "available": [dep],
            "projects": [
                {
                    "id": "A",
                    "dependencies": [dep],
                    "current": config,
                    "target": dict(config, schema=2),
                }
            ],
        },
        89: {
            "permits": [
                {
                    "id": "L",
                    "kind": "voice",
                    "regions": ["CN"],
                    "revoked": False,
                    "export": True,
                    "from": "2026-08-01",
                    "days": 30,
                }
            ],
            "assets": [
                {
                    "id": "句一",
                    "license": "L",
                    "region": "CN",
                    "kind": "voice",
                    "queue": "2026-08-02",
                    "review": "2026-08-03",
                    "export": "2026-08-04",
                    "outputs": ["主片"],
                }
            ],
        },
        90: {
            "versions": version,
            "timeout": 500,
            "tasks": [
                dict(
                    id="示例",
                    domain="机械",
                    options=["A", "B"],
                    answer="A",
                    **{
                        k: {
                            "version": v,
                            "choice": "A",
                            "ms": 8,
                            "authorized": True,
                            "confidence": 0.7,
                        }
                        for k, v in version.items()
                    },
                )
            ],
        },
    }
