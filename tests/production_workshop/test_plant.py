"""Independent numerical checks for 401–450 and invalid inputs for each task."""

import csv
import hashlib
import io
import json
import math
import struct
from copy import deepcopy
from xml.etree import ElementTree

import pytest

from frametrace.production_lab.core import checked_files, encode, validate
from frametrace.production_workshop import plant

T = {t.step: t for t in plant.features()}
assert list(T) == list(range(401, 451))


def run(step, **changes):
    task = T[step]
    data = task.example | changes
    validate(task, data)
    initial = deepcopy(data)
    result = task.run(data)
    assert data == initial
    assert result.summary and result.warnings
    checked_files(result.files)
    encode(result.data)
    for name, blob in result.files.items():
        if name.endswith(".csv"):
            header, *table = csv.reader(io.StringIO(blob.decode("utf-8-sig")))
            assert header and all(len(row) == len(header) for row in table)
        if name.endswith(".svg"):
            root = ElementTree.fromstring(blob)
            assert root.tag.endswith("svg") and root.attrib["viewBox"] == "0 0 1280 720"
            assert not any(t.tag.endswith("script") for t in root.iter())
        if name.endswith(".dxf"):
            lines = blob.decode("ascii").splitlines()
            assert len(lines) % 2 == 0 and lines[-2:] == ["0", "EOF"]
            assert "$INSUNITS" in lines and "ENTITIES" in lines
            assert "LINE" in lines or "CIRCLE" in lines
    return result


@pytest.mark.parametrize(
    ("step", "dimensions", "volume"),
    [
        (
            401,
            [120, 120, 80],
            math.pi * ((60**2 - 6 * 25) * 12 + 30**2 * 68 - 24**2 * 80),
        ),
        (402, [86, 86, 38], math.pi * (43**2 * 38 - 8**2 * 5 - 36**2 * 27 - 40**2 * 6)),
        (403, [100, 100, 76], math.pi * (2 * 50**2 * 4 + 25**2 * 68 - 12.5**2 * 76)),
        (404, [120, 100, 8], (12000 - 12 * math.pi * 7.5**2) * 8),
        (405, [50, 32, 150], (50 * 3 + 29 * 6 + 9 * 2 * 3) * 150),
        (406, [90, 90, 3], math.pi * (45**2 - 10**2 - 14 * 2.5**2) * 3),
        (407, [90, 46, 18], 90 * 46 * 6 + math.pi * (14**2 * 12 - 7**2 * 18)),
        (408, [140, 100, 5], (140 * 100 - 3450) * 5),
        (409, [60, 90, 8], (60 * 90 - 42 * 24 - 2 * math.pi * 4**2) * 8),
        (410, [45, 32, 180], (45 * 32 - 40 * 26) * 180),
    ],
)
def test_solid(step, dimensions, volume):
    result = run(step)
    assert result.data["solids"] == 1 and not result.data["manufacturing_approved"]
    assert result.data["volume_mm3"] == pytest.approx(volume, rel=1e-8)
    assert result.data["size_mm"] == pytest.approx(dimensions, abs=1e-5)
    mesh = result.files["part.glb"]
    assert struct.unpack("<4sII", mesh[:12]) == (b"glTF", 2, len(mesh))
    assert json.loads(result.files["parameters.json"]) == T[step].example
    assert (
        result.data["step_sha256"]
        == hashlib.sha256(result.files["part.step"]).hexdigest()
    )
    assert result.files == run(step).files


@pytest.mark.parametrize(
    ("step", "key", "expected"),
    [
        (411, "inlet_mm", 0.22),
        (412, "shift_mm", 26),
        (
            413,
            "length_mm",
            2 * math.sqrt(200**2 - 40**2) + 120 * math.pi + 80 * math.asin(0.2),
        ),
        (414, "travel_mm", math.sqrt(160**2 + 80**2 - 160 * 80) - 80),
        (415, "radius_mm", 100),
        (416, "height_mm", 10),
        (417, "height_mm", 80),
        (418, "travel_mm", 318),
        (419, "area_mm2", 2 * math.sqrt(3) * 30**2 - math.pi * 144),
        (420, "failed", [2]),
        (421, "return_m3h", 60),
        (422, "capture_pct", 100 * 30.25 / 33),
        (423, "grade_pct", 20),
        (424, "liberation_pct", 60),
        (425, "negative_um", [15]),
        (426, "removed_g", 70),
        (427, "first_m3h", 90),
        (428, "weighted_minutes", 10.5),
        (429, "density_t_m3", 10 / 7),
        (430, "unmet_m3", 20),
        (431, "shaft_kw", 7500),
        (432, "residual_kw", 2900),
        (433, "bleed_kg_s", 2),
        (434, "ua_kw_k", 418 * math.log(2)),
        (435, "liquid_kg_s", 2),
        (436, "reference_m3", 150),
        (437, "oil_m3", 150),
        (438, "change_m3", 35),
        (439, "change_m3", -6.25 * math.pi),
        (440, "mwh_thermal", 1),
        (441, "mtbf_h", 44),
        (442, "median_h", 40),
        (443, "short", [2]),
        (444, "slope_mm_h", 0.01),
        (445, "largest_delta_k", 8),
        (446, "matches_hz", [24.8, 50]),
        (447, "span_error_delta_pp", 2),
        (448, "total_min", 100),
        (449, "due", ["A", "B"]),
        (450, "pairs", [["P1", "异响", "001", "003", 21]]),
    ],
)
def test_known_sample(step, key, expected):
    result = run(step)
    assert result.data[key] == (
        expected if isinstance(expected, list) else pytest.approx(expected)
    )
    if 412 <= step <= 420:
        assert any(f.endswith(".dxf") for f in result.files)
    payload = next(raw for name, raw in result.files.items() if name.endswith(".json"))
    assert json.loads(payload) == json.loads(encode(result.data))


BAD = {
    401: {"pcd": 66},
    402: {"seat": 33},
    403: {"core": 25},
    404: {"row_pitch": 7},
    405: {"opening": 44},
    406: {"skip": 15},
    407: {"center": [13, 25]},
    408: {"pitch": 3},
    409: {"edge": 4},
    410: {"walls": [40, 5, 2, 2]},
    411: {"inlet": [24, 24]},
    412: {"diagonal": 400},
    413: {"centers": 120},
    414: {"base": [80, 0]},
    415: {"rise": 61},
    416: {"main": 60},
    417: {"angle": 90},
    418: {"x": 10},
    419: {"bore": 60},
    420: {"scale": 0},
    421: {"solids": 0},
    422: {"under": 20},
    423: {"cuts": [{"id": "A", "seconds": 1, "rate": 20, "moisture": 100, "grade": 5}]},
    424: {"classes": [{"name": "A", "mass": 1, "grade": 0, "free": 30}]},
    425: {"water_under": 80},
    426: {"rinse": [10, -1]},
    427: {"first": 80},
    428: {"trains": [{"name": "A", "tanks": [10], "fill": 80, "percent": 99}]},
    429: {"minerals": [{"name": "A", "share": 90, "density": 2}]},
    430: {"initial": 101},
    431: {"bleed": 10},
    432: {"input": 3100},
    433: {"outlet": 3000},
    434: {"outlet": 40},
    435: {"actual": 3000},
    436: {"reference": {"p": 0, "t": 20, "z": 1}},
    437: {
        "lots": [{"name": "A", "mass": 20, "water": 90, "sediment": 11, "density": 1}]
    },
    438: {"finish": 3000},
    439: {
        "pipes": [{"id": "x", "bore": 100, "length": 100, "before": {}, "after": {}}]
    },
    440: {"fuels": [{"name": "x", "volume": 30, "lhv": 0}]},
    441: {"repairs": [[90, 100]]},
    442: {"assets": [{"name": "A", "hours": 20, "failed": "yes"}]},
    443: {"runs": [[1, 10], [9, 12]]},
    444: {"readings": [[1, 1], [2, 2], [2, 3]]},
    445: {"checks": T[445].example["checks"][:1] * 2},
    446: {"speed": 0},
    447: {"checks": T[447].example["checks"][:1]},
    448: {"events": [{"id": "x", "fault": "A", "minutes": -2}]},
    449: {"hours": 800},
    450: {
        "window": 24,
        "events": [
            {"ticket": "X", "asset": "P", "symptom": "S", "start": 1, "end": 4},
            {"ticket": "Y", "asset": "P", "symptom": "S", "start": 2, "end": 3},
        ],
    },
}
assert BAD.keys() == T.keys()


@pytest.mark.parametrize("step", BAD)
def test_rejects_bad_parameters(step):
    with pytest.raises(ValueError):
        run(step, **BAD[step])


def test_hole_path_and_arm_extremes():
    assert run(418).data["points"][4] == [5, 105, 40]
    assert run(414, range=[-180, 180]).data["travel_mm"] == pytest.approx(160)
    assert run(413, left=80).data["left_wrap_deg"] == 180
    assert run(420).data["offsets"][0][-1] == pytest.approx(0.1)
    assert not run(420, points=[[0, 0, 0.06, 0.08]]).data["failed"]


def test_mineral_conservation_and_excess():
    reclaimed = run(421, demand=40).data
    assert reclaimed["surplus_m3h"] == 20 and reclaimed["makeup_m3h"] == 0
    assert (
        reclaimed["lost_m3h"] + reclaimed["return_m3h"] + reclaimed["surplus_m3h"]
        == 100
    )
    entries = run(422).data["streams"]
    assert entries[0][2] == pytest.approx(entries[1][2] + entries[2][2])
    assert run(425).data["series"][0][-1] == pytest.approx(-20)
    assert run(426).data["held_g"] == pytest.approx(10)
    assert run(427, first=80, second=20).data["first_m3h"] == 30
    volume = run(430).data
    assert volume["overflow_m3"] == 15 and volume["final_m3"] == 10


def test_heat_and_metrology_crosschecks():
    assert run(431).data["heat_kw"] == 4000
    assert run(432, fuel=0.5).data["needs_review"] is True
    assert run(435, actual=500).data["dryness_pct"] == 0
    assert run(436, reference={"p": 100, "t": 313.15, "z": 1}).data[
        "reference_m3"
    ] == pytest.approx(300)
    assert (
        run(
            437,
            lots=[
                {"name": "x", "mass": 100, "water": 90, "sediment": 10, "density": 1}
            ],
        ).data["oil_t"]
        == 0
    )
    assert run(438, start=2000, finish=0).data["change_m3"] == -70


def test_machine_timeline_edges():
    assert run(441).data["mttr_h"] == 4
    assert run(442).data["survival_pct"] == 37.5
    assert (
        run(442, assets=[{"name": "A", "hours": 25, "failed": False}]).data["median_h"]
        is None
    )
    assert run(443, short=3).data["short"] == []
    assert run(444).data["intercept_mm"] == pytest.approx(1.0)
    assert run(449).data["schedule"][0][3] == 2
    assert run(450, window=20).data["pairs"] == []


def test_sheet_escapes_untrusted_titles():
    result = run(448, events=[{"id": "T", "fault": "=a<b&", "minutes": 1}])
    assert "&lt;" in result.files["pareto.svg"].decode()
    assert "'=a<b&" in result.files["pareto.csv"].decode("utf-8-sig")
