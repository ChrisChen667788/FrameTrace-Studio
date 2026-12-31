"""Synthetic checks only. No field results or independent C08 decision."""

from copy import deepcopy
from decimal import localcontext
from fractions import Fraction

import pytest

from frametrace.advisor.plant import plant_slurry
from frametrace.advisor.runner import batch
from frametrace.slurry_balance import calculate, example


def test_example_is_fresh_and_immutable_and_locates_each_measurement():
    worksheet = example()
    original = deepcopy(worksheet)
    result = calculate(worksheet)
    assert worksheet == original
    assert result["seconds"] == "600" and result["ok"]
    assert [
        (r["id"], r["solid_kg_s"], r["liquid_kg_s"], r["solid_kg"], r["liquid_kg"])
        for r in result["rows"]
    ] == [
        ("feed", "40", "60", "24000", "36000"),
        ("under", "28", "12", "16800", "7200"),
        ("over", "12", "48", "7200", "28800"),
    ]
    assert result["totals"]["total"] == {
        "in": "100",
        "out": "100",
        "residual": "0",
        "in_kg": "60000",
        "out_kg": "60000",
        "residual_kg": "0",
        "ok": True,
    }
    for row, src in zip(result["rows"], original["streams"], strict=True):
        for field in ("id", "source", "start", "end", "condition", "direction"):
            assert row[field] == src[field]
    result["rows"][0]["source"] = "另一行"
    assert worksheet == original == example()


@pytest.mark.parametrize(
    ("rate", "pct", "limit", "expected", "fails"),
    [
        # Change only overflow. Residual signs are in minus out, not magnitudes.
        (60, 30, "0.01", ("0", "-6", "6"), {"solid", "liquid"}),
        (60, 10, "0.01", ("0", "6", "-6"), {"solid", "liquid"}),
        (48, 25, 0, ("12", "0", "12"), {"total", "liquid"}),
        (64, 25, 0, ("-4", "-4", "0"), {"total", "solid"}),
        ("59.988", 20, "0.01", ("0.012", "0.0024", "0.0096"), {"total"}),
        ("60.012", 20, "0.01", ("-0.012", "-0.0024", "-0.0096"), {"total"}),
        ("60.01", 20, "0.01", ("-0.01", "-0.002", "-0.008"), set()),
        ("59.99", 20, "0.01", ("0.01", "0.002", "0.008"), set()),
        (
            60,
            "20.000000001",
            "0",
            ("0", "-0.0000000006", "0.0000000006"),
            {"solid", "liquid"},
        ),
    ],
)
def test_tolerance_checked_independently_against_unrounded_rates(
    rate, pct, limit, expected, fails
):
    d = example()
    d["streams"][2].update(kg_s=rate, solids_pct=pct)
    d["tolerance_kg_s"] = limit
    result = calculate(d)
    totals = result["totals"]
    assert {k for k, v in totals.items() if not v["ok"]} == fails
    assert result["ok"] == (not fails)
    for key, residual in zip(("total", "solid", "liquid"), expected, strict=True):
        assert totals[key]["residual"] == residual
        assert Fraction(totals[key]["residual_kg"]) == 600 * Fraction(residual)


def test_multiple_inputs_pure_solid_and_liquid():
    d = example()
    feed, *outlets = d["streams"]
    d["streams"] = [
        {**feed, "kg_s": 40, "solids_pct": 100},
        {
            **feed,
            "id": "water",
            "kg_s": 60,
            "solids_pct": 0,
            "source": "教学表 A 第 4 行",
        },
        *outlets,
    ]
    result = calculate(d)
    assert result["ok"]
    assert result["rows"][0]["liquid_kg_s"] == result["rows"][1]["solid_kg_s"] == "0"
    d["streams"].reverse()
    assert calculate(d)["totals"] == result["totals"]


def test_precision_uses_source_digits_under_small_host_decimal_context():
    d = example()
    d["streams"] = [
        {
            **d["streams"][0],
            "kg_s": "999999999.999999999",
            "solids_pct": "99.999999999",
        },
        {
            **d["streams"][1],
            "kg_s": "999999999.999999998",
            "solids_pct": "99.999999999",
        },
    ]
    d["tolerance_kg_s"] = 0
    with localcontext() as ctx:
        ctx.prec = 3
        totals = calculate(d)["totals"]
        assert ctx.prec == 3
    assert totals["total"]["residual"] == "0.000000001"
    assert totals["solid"]["residual"] == "0.00000000099999999999"
    assert totals["liquid"]["residual"] == "0.00000000000000000001"
    assert totals["liquid"]["residual_kg"] == "0.000000000000000006"
    assert all(not v["ok"] for v in totals.values())


def test_full_table_uses_exact_amounts_against_integer_rational_oracle():
    row = example()["streams"][0]
    streams = [
        {
            **row,
            "id": f"F{i}",
            "source": f"表1行{i}",
            "direction": "out" if i % 7 == 0 else "in",
            "kg_s": f"999999999.{i:09d}",
            "solids_pct": f"{i % 100}.{999999999 - i}",
            "start": "0001-01-01T00:00:00Z",
            "end": "9999-12-31T23:59:59Z",
        }
        for i in range(300)
    ]
    d = {**example(), "streams": streams}
    result = calculate(d)
    assert result["seconds"] == "315537897599"
    for side in ("in", "out"):
        rates = [s for s in streams if s["direction"] == side]
        total = sum(Fraction(s["kg_s"]) for s in rates)
        solid = sum(
            Fraction(s["kg_s"]) * Fraction(s["solids_pct"]) / 100 for s in rates
        )
        for phase, expected in (
            ("total", total),
            ("solid", solid),
            ("liquid", total - solid),
        ):
            t = result["totals"][phase]
            assert Fraction(t[side]) == expected
            assert Fraction(t[side + "_kg"]) == expected * 315537897599
    streams.append(row)
    with pytest.raises(ValueError, match="300"):
        calculate(d)


def test_common_absolute_window_can_have_different_local_offsets():
    d = example()
    d["streams"][1].update(start="2026-01-01T00:00Z", end="2026-01-01T00:10Z")
    d["streams"][2].update(
        start="2025-12-31T19:00:00-05:00", end="2025-12-31T19:10:00-05:00"
    )
    result = calculate(d)
    assert result["seconds"] == "600" and result["ok"]
    assert result["rows"][2]["start"] == "2025-12-31T19:00:00-05:00"


@pytest.mark.parametrize("key", sorted(example()["streams"][0]))
def test_do_not_fill_a_missing_field_from_other_rows_or_examples(key):
    d = example()
    del d["streams"][1][key]
    for entry in (calculate, plant_slurry):
        with pytest.raises(ValueError, match=f"第 2 行.*{key}"):
            entry(d)


@pytest.mark.parametrize(
    ("key", "bad"),
    [
        ("kg_s", 0),
        ("kg_s", -1),
        ("kg_s", 1_000_000_001),
        ("kg_s", True),
        ("kg_s", "10t/h"),
        ("kg_s", "1e1"),
        ("kg_s", "1,000"),
        ("kg_s", "0.0000000001"),
        ("kg_s", "５"),
        ("kg_s", "00"),
        ("solids_pct", "100.000000001"),
        ("solids_pct", "40%"),
        ("solids_pct", -0.1),
        ("solids_pct", float("inf")),
        ("solids_pct", float("nan")),
        ("solids_pct", None),
        ("solids_pct", " 30"),
        ("id", "Ｆｅｅｄ"),
        ("source", "教学表 a  第 １ 行"),
        ("source", ""),
        ("source", "A\nB"),
        ("source", "A\u202eB"),
        ("source", "A" * 121),
        ("condition", "教学示例 B"),
        ("condition", "  "),
        ("condition", ["A"]),
        ("start", "2026-01-01T08:00:01+08:00"),
        ("end", "2026-01-01T08:10:01+08:00"),
        ("start", "2026-01-01T08:00:00"),
        ("end", "2026-01-01T08:00:00+08:00"),
        ("end", "2026-01-01T07:59:59+08:00"),
        ("end", "2026-01-01T00:10-00:00"),
        ("start", "2026-01-01T08:00+07:60"),
        ("start", "2026-02-29T08:00+08:00"),
        ("direction", "入口"),
        ("direction", []),
        ("unit", "t/h"),
        ("density", 1),
        ("solids_vol_pct", 0.4),
    ],
)
def test_invalid_row_marks_its_position(key, bad):
    d = example()
    d["streams"][2][key] = bad
    with pytest.raises(ValueError, match="第 3 行"):
        calculate(d)


@pytest.mark.parametrize(
    "bad",
    [
        {"steady": 1},
        {"steady": "true"},
        {"steady": False},
        {"tolerance_kg_s": -1},
        {"tolerance_kg_s": "NaN"},
        {"tolerance_kg_s": 10**9 + 1},
        {"tolerance_kg_s": False},
        {"basis": "volume"},
        {"streams": None},
        {"streams": [None, None]},
        {"streams": example()["streams"][1:]},
    ],
)
def test_invalid_scenario_never_yields_a_decision(bad):
    with pytest.raises(ValueError):
        calculate({**example(), **bad})


def test_invalid_advisor_step_blocks_downstream_process_instead_of_using_example():
    d = example()
    del d["streams"][0]["start"]
    steps = batch(
        [{"id": "plant_slurry"}, {"id": "plant_circuit"}], {"plant_slurry": d}
    )
    assert [s["status"] for s in steps] == ["invalid", "skipped"]
    assert "start" in steps[0]["note"] and all("output" not in s for s in steps)
    with pytest.raises(ValueError):
        plant_slurry({key: value for key, value in d.items() if key != "steady"})
