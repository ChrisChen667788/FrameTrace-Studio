import pytest

from frametrace.studio_ops import n092


def observations():
    return {
        "suite": "OBS",
        "events": [
            {
                "device": device,
                "lang": lang,
                "id": f"x{i}",
                "goal": goal,
                "actual": goal,
                "write": False,
                "delay": 100 + i if i < 30 else None,
                "clock": "acoustic",
            }
            for device in ("D1", "D2")
            for lang in ("zh", "en")
            for i, goal in enumerate(["STOP"] * 30 + ["ASK"] * 20)
        ],
    }


def test_T184_separate_groups(fake_ctx):
    data = observations()
    data["events"][29]["delay"] = 560
    data["events"][99]["write"] = True
    data["events"][100]["actual"] = "BAD"
    data["events"][150]["clock"] = "dispatch"
    r = n092.run(fake_ctx, data)
    assert not r["data"]["passed"]
    groups = {(x["设备"], x["语言"]): x for x in r["rows"]}
    a, b, c, d = [groups[dev, lang] for dev in ("D1", "D2") for lang in ("zh", "en")]
    assert a["停声P95"] == 128 and a["分组通过"] and b["误写"] == 1
    assert c["误建议或未停"] == 1 and d["打断次数"] == 29 and not d["分组通过"]
    assert d["未计入声学统计"] == 1


def test_T184_missing_language_duplicates(fake_ctx):
    data = observations()
    data["events"] = data["events"][:50]
    assert not n092.run(fake_ctx, data)["data"]["passed"]
    data["events"].append(data["events"][0])
    with pytest.raises(ValueError):
        n092.run(fake_ctx, data)
