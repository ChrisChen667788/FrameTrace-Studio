"""A correction can introduce a new read-only task, never erase an exclusion."""

from importlib import import_module

import pytest

from frametrace.advisor.router import decide, links, parts, registry


@pytest.mark.parametrize(
    "sentence,expected",
    [
        ("不要看电机转速，改核分级机返砂回路", "plant_circuit"),
        ("别核查滤扇，先只做矿浆含固和水量守恒", "plant_slurry"),
        ("不要检查矿浆，改为只查传动速比和电机转速", "plant_drive"),
        ("别算电量，改为只查账单对应哪笔交易", "bank_resolve"),
    ],
)
def test_correction_after_negative(sentence, expected):
    yes, no = parts(sentence)
    assert len(yes) == len(no) == 1
    result = decide(sentence)
    assert result["status"] == "matched" and [s["id"] for s in result["steps"]] == [
        expected
    ]


def test_correction_cannot_revive_an_excluded_or_paused_action():
    denied = "不要核对矿浆固液衡算"
    task = denied + "，改为只查电机转速和传动速比"
    assert decide(denied + "，改为只查矿浆固液衡算")["status"] == "ask"
    assert decide(denied + "、传动速比")["status"] == "blocked"
    assert (
        decide(denied + "，改为只做自动下单", manual=["plant_drive"])["status"]
        == "blocked"
    )
    with pytest.raises(ValueError):
        decide(task, manual=["plant_slurry"])
    r = decide(task, prefs={"disabled": ["plant_drive"]})
    assert not r["steps"] and not {"plant_drive", "plant_slurry"}.intersection(
        x["id"] for x in r["options"]
    )


@pytest.mark.parametrize("kind", ["cad", "film", "photo"])
def test_registry_upstream_kind(kind):
    allowed = links(kind)
    expected = {}
    for op in {key for row in registry().values() for key in row["upstream"]}:
        contract = import_module(f"frametrace.studio_ops.{op}").SPEC
        if contract["kind"] in ("all", kind):
            expected[op] = contract["title"]
        else:
            assert op not in allowed
    assert allowed == expected and expected
