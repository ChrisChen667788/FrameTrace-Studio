"""Additional functional checks from the second review, never approval receipts."""

import pytest

from frametrace.production_lab.core import feature


def source(text, unit):
    return (
        feature(201)
        .run(
            {
                "pages": [{"id": "A", "body": text}],
                "claims": [
                    {
                        "id": "Q",
                        "page": "A",
                        "quote": text[2:-1],
                        "value": 35,
                        "unit": unit,
                    }
                ],
            }
        )
        .data["anchors"][0]
    )


@pytest.mark.parametrize(
    ("whole", "truncated"),
    [
        ("t/h", "t"),
        ("吨／小时", "吨"),
        ("kg / s", "kg"),
        ("m³", "m"),
        ("m²/s", "m²"),
        ("N·m", "N"),
        ("N m", "N"),
        ("kg m⁻³", "kg"),
        ("m^3", "m"),
        ("m3", "m"),
    ],
)
def test_201_unit_is_not_a_prefix(whole, truncated):
    line = f"📊 机组给料 35 {whole}。"
    with pytest.raises(ValueError):
        source(line, truncated)
    result = source(line, whole)
    assert line[result["start"] : result["end"]] == line[2:-1]


@pytest.mark.parametrize("prefix", ["1e", "4.25E", "2e+"])
def test_201_exponent_is_not_a_measurement(prefix):
    with pytest.raises(ValueError):
        source(f"📊 功率 {prefix}35 kW。", "kW")
    assert source("📊 功率 35 kW 正常。", "kW")["value"] == 35


@pytest.mark.parametrize(
    ("value", "places", "expected"),
    [
        (987654321098.7654, 6, "987654321098.765400"),
        (1.235, 2, "1.24"),
        (-1.235, 2, "-1.24"),
        (0.00000001, 6, "0.000000"),
    ],
)
def test_210_exact_display(value, places, expected):
    report = feature(210).run(
        {
            "metrics": [
                {
                    "id": "k",
                    "value": value,
                    "decimals": places,
                    "unit": "t",
                    "source": "a1",
                }
            ],
            "script": "合计{k}。",
        }
    )
    assert report.data["text"] == "合计" + expected + "t。"
    assert report.data["labels"][0]["display"] == expected + "t"
    assert report.files["script.txt"].decode() == report.data["text"]


def test_121_near_parallel_does_not_change_line_gap():
    d = {
        "p": [0, 0, 0],
        "q": [1, 0, 0],
        "u": [0, 0, 1],
        "v": [1e-5, 0, 1e6],
        "angle": 1,
        "offset": 2,
    }
    result = feature(121).run(d)
    assert result.data["line_gap_mm"] == 0 and result.data["offset_mm"] == 1
    assert feature(121).run({**d, "v": [0, 0, -4]}).data["line_gap_mm"] == 1
    assert feature(121).run({**d, "q": [1, 3, 0]}).data["line_gap_mm"] == pytest.approx(
        3
    )


def test_126_depth_boundary_and_genuine_interference():
    d = {"plates": [1.7, 2], "length": 13.8, "thread": 10.1, "depth": 10.1, "pitch": 1}
    got = feature(126).run(d)
    assert got.data["remaining_mm"] == 0 and len(got.warnings) == 1
    assert len(feature(126).run({**d, "length": 13.80000001}).warnings) == 3


def test_127_allow_contact_not_overlap():
    d = {
        "length": 100,
        "width": 0.2,
        "start": 0.1,
        "obstacles": [{"id": "X", "low": 0.3, "high": 50}],
    }
    assert feature(127).run(d).data["positive_mm"] == 0
    with pytest.raises(ValueError):
        feature(127).run({**d, "width": 0.200000001})


@pytest.mark.parametrize(
    ("step", "key", "change", "hint"),
    [
        (178, "points", {"low": 7, "high": 6}, "下限"),
        (180, "labels", {"x": 0}, "锚点横坐标"),
        (180, "labels", {"y": 0}, "锚点纵坐标"),
    ],
)
def test_chart_validation_identifies_the_field(step, key, change, hint):
    item = feature(step)
    value = item.example
    value[key][0].update(change)
    with pytest.raises(ValueError, match=hint):
        item.run(value)
