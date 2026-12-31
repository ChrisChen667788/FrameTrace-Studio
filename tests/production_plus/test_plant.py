"""Independent example oracles and rejection cases for the 50 plant tools."""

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
from frametrace.production_plus.plant import features

TASKS = {f.step: f for f in features()}
assert list(TASKS) == list(range(251, 301))


def run(step, **patch):
    task = TASKS[step]
    values = task.example | patch
    original = deepcopy(values)
    validate(task, values)
    result = task.run(values)
    assert original == values
    assert result.summary
    checked_files(result.files)
    encode(result.data)
    for name, raw in result.files.items():
        if name.endswith(".csv"):
            header, *rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")))
            assert header and all(len(r) == len(header) for r in rows)
    return result


def circle_cut(r):
    # Half of the strip inside a radius r, by sector plus two triangles.
    angle = math.asin(3 / r)
    return angle * r * r + 3 * math.sqrt(r * r - 9)


@pytest.mark.parametrize(
    ("step", "volume", "size"),
    [
        (251, (60 * 36 - 400) * 80, [60, 36, 80]),
        (
            252,
            (6 * 12 * 12 / math.sqrt(3) - 64 * math.pi) * 20,
            [48 / math.sqrt(3), 24, 20],
        ),
        (253, (42 * 10 + 20 * 20 - 36 * math.pi) * 60, [42, 30, 60]),
        (254, (90 * 48 - 22 * 60.2) * 8, [90, 48, 8]),
        (255, 12 * 25 * 50, [48, 20, 25]),
        (256, math.pi * (1600 * 12 - 500 * 4), [80, 80, 12]),
        (
            257,
            (459 * math.pi - circle_cut(30) + circle_cut(21)) * 22,
            [30 + math.sqrt(891), 60, 22],
        ),
        (258, 120 * 44 * 15 + 2 * 49 * math.pi * 22, [120, 44, 37]),
        (259, (70 * 32 - 36 * 16) * 120, [70, 32, 120]),
        (260, (59 * 28 - 7 * 5 * 18) * 4, [59, 28, 4]),
    ],
)
def test_cad_roundtrip_volume_mesh_and_repeat(step, volume, size, tmp_path):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    r = run(step)
    assert r.files == run(step).files
    assert json.loads(r.files["part.json"]) == r.data
    assert json.loads(r.files["parameters.json"]) == TASKS[step].example
    assert r.data["size_mm"] == pytest.approx(size, abs=1e-6)
    assert r.data["solids"] == 1 and r.data["manufacturing_approved"] is False
    path = tmp_path / "independent.step"
    path.write_bytes(r.files["part.step"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == r.data["step_sha256"]
    reader = STEPControl_Reader()
    assert (
        reader.ReadFile(str(path)) == IFSelect_RetDone and reader.TransferRoots() == 1
    )
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(reader.OneShape(), props)
    assert props.Mass() == pytest.approx(volume, rel=1e-7)
    raw = r.files["part.glb"]
    magic, v, total, n, tag = struct.unpack_from("<4sIII4s", raw)
    assert (magic, v, total, tag) == (b"glTF", 2, len(raw), b"JSON")
    gltf = json.loads(raw[20 : 20 + n])
    positions = gltf["accessors"][0]
    assert positions["count"] == r.data["mesh"]["vertices"]
    start = 28 + n + gltf["bufferViews"][positions["bufferView"]]["byteOffset"]
    points = list(
        struct.iter_unpack("<3f", raw[start : start + 12 * positions["count"]])
    )
    assert [1000 * (max(ax) - min(ax)) for ax in zip(*points)] == pytest.approx(
        size, abs=0.04
    )


def test_cad_new_inputs_change_actual_shape():
    f = run(254, right=32)
    assert f.data["volume_mm3"] == pytest.approx(8 * (90 * 48 - 62 * 22))
    assert f.files["part.glb"] != run(254).files["part.glb"]


def test_261_rotations_and_contact():
    assert run(261).data["pairs"][0][3] == pytest.approx(-1)
    boxes = TASKS[261].example["boxes"]
    boxes[1]["center"] = [7, 0, 0]
    assert run(261, boxes=boxes).data["pairs"][0][2] == "接触"
    boxes[1]["center"] = [0, 0, 7]
    assert run(261, boxes=boxes).data["pairs"][0][2] == "分离"


def test_262_split_wrap_and_pivot():
    a, b = run(262).data["stops"][0]["closed_deg"]
    assert a == pytest.approx([0, 60]) and b == pytest.approx([300, 360])
    assert run(262, stops=[{"id": "Z", "xy": [0, 0], "radius": 8}]).data["stops"][0][
        "closed_deg"
    ] == [[0, 360]]


def test_263_internal_and_parallel():
    assert run(263).data == {"closest_mm": [[5, 0, 0], [5, 0, 4]], "gap_mm": 1}
    assert run(263, second=[[15, 0, 0], [17, 0, 0]]).data["gap_mm"] == 2


def test_264_moving_and_equal_velocity():
    assert run(264).data["contact_s"] == [["甲", "乙", 4, 6]]
    moves = TASKS[264].example["moves"]
    moves[1].update(start=[0, 2, 0], end=[10, 2, 0])
    assert run(264, moves=moves).data["contact_s"][0][2:] == [0, 10]


def test_265_augmenting_path_reassigns_first_choice():
    result = run(265).data
    assert {tuple(row[:2]) for row in result["pairs"]} == {("P2", "H1"), ("P1", "H2")}
    assert not result["unused_pins"]


def test_266_subset_is_bounded():
    assert run(266).data == {
        "ids": ["A", "B"],
        "filled_um": 490,
        "residual_um": 110,
        "error_um": -5,
    }
    assert run(266, gap=800, target=0).data["filled_um"] == 690


def test_267_offset_counts_once():
    data = run(267).data
    assert data["min_gap_mm"] == pytest.approx(-0.1) and data["critical_z_mm"] == 40


def test_268_bonus_and_outside_size():
    row = run(268).data["holes"][0]
    assert row[1:3] == pytest.approx([0.2, 0.2]) and row[3] == "范围内"
    assert run(268, limits=[10.2, 10.3]).data["holes"][0][2:] == [None, "孔径越界"]


def test_269_sine_and_constant():
    x = run(269).data
    assert x["amplitude_um"] == 5 and x["residual_range_um"] < 1e-9
    assert run(269, readings=[7] * 8).data["peak_deg"] is None


def test_270_plane_and_vertical_residuals():
    assert run(270).data["z_coefficients"] == pytest.approx([0.1, 0.2, 2])
    data = run(270, xyz=[[0, 0, 1], [1, 0, -1], [0, 1, -1], [1, 1, 1]]).data
    assert data["normal_spread_mm"] == 2


def test_271_component_closure():
    data = run(271).data
    assert [data["product_t_h"], data["grade_pct"], data["recycle_t_h"]] == [20, 75, 25]
    for _, feed, gross, back, product, tail in data["streams"]:
        assert feed + back == pytest.approx(gross)
        assert product + tail == pytest.approx(feed)


def test_272_geometric_cutpoint():
    assert run(272).data == {
        "d25_um": 50,
        "d50_um": 100,
        "d75_um": 200,
        "imperfection": 0.75,
    }


def test_273_lower_screen_uses_remainder():
    assert run(273).data["products_t_h"] == [60, 12, 28]


def test_274_conservation_two_assays():
    assert run(274).data["products_t_h"] == [["A", 50], ["B", 20], ["C", 30]]


def test_275_water_and_solids():
    d = run(275).data
    assert d["capture_pct"] == pytest.approx(95)
    assert d["water_to_filtrate_t_h"] == pytest.approx(48)
    assert d["filtrate_solids_t_h"] + d["cake_t_h"] * 0.76 == pytest.approx(40)


def test_276_cumulative_not_arithmetic_grade():
    d = run(276).data
    assert d["curve"][-1] == pytest.approx([3, 300, 160 / 3, 80])
    assert d["tail_grade_pct"] == pytest.approx(40 / 7)


def test_277_weighted_energy():
    d = run(277).data
    assert [d["gross_kwh_t"], d["net_kwh_t"], d["net_kwh"]] == [19, 16, 80]


def test_278_binding_upper_and_lower():
    assert run(278).data["take_t"] == pytest.approx([60, 20])
    assert run(278, inventory=[20, 100]).data["take_t"] == pytest.approx([20, 20])
    assert run(278, range=[60, 60]).data["take_t"] == [0, 20]


def test_279_zero_denominator():
    a, b = run(279).data["pairs"]
    assert a[1:3] == pytest.approx([2, 10])
    assert b[2:] == [None, "无分母"]


def test_280_exact_piecewise_linear_moments():
    d = run(280).data
    assert [d["area_mg_s_l"], d["mean_s"], d["std_s"]] == pytest.approx(
        [6, 2, math.sqrt(2 / 3)]
    )
    ramp = run(
        280,
        samples=[{"second": 2, "concentration": 1}, {"second": 5, "concentration": 4}],
    )
    assert ramp.data["mean_s"] == pytest.approx(4)


def test_281_serial_transit():
    d = run(281).data
    assert d["volume_m3"] == pytest.approx(0.075 * math.pi)
    assert d["transit_s"] == pytest.approx(7.5 * math.pi)


def test_282_reverse_and_global_cancellation():
    assert run(282).data["flagged"] == []
    d = run(282, links=[{"id": "L", "start": "池", "end": "用户", "volume": 9}]).data
    assert len(d["flagged"]) == 2 and d["residual_m3"] == 0


def test_283_tangent_subtraction():
    assert run(283).data["length_mm"] == pytest.approx(160 + 10 * math.pi)


def test_284_outer_shell():
    d = run(284).data
    assert [d["area_m2"], d["volume_m3"]] == pytest.approx(
        [1.4 * math.pi, 0.024 * math.pi]
    )


def test_285_signed_exchange():
    d = run(285).data
    assert [d["final_kwh"], d["loss_kwh"]] == [48, 4]
    assert run(285, hours=[0, 0], factors=[100, 100, 90]).data[
        "final_kwh"
    ] == pytest.approx(32.4)


def test_286_weighted_heat_capacity():
    d = run(286).data
    assert d["mixed_c"] == 50 and d["heat_kj"] == [["甲", -400], ["乙", 400]]


def test_287_no_grandchild_double_count():
    d = run(287, meters=TASKS[287].example["meters"][::-1]).data
    assert [r[3] for r in d["meters"]] == [20, 50, 30]


def test_288_distinct_peaks_and_zero_profile():
    d = run(288).data
    assert d["peak_indices"] == [1] and d["coincidence"] == pytest.approx(10 / 14)
    assert (
        run(288, loads=[{"id": a, "kw": [0, 0]} for a in "AB"]).data["coincidence"]
        is None
    )


def test_289_merge_before_split():
    lines = TASKS[289].example["lines"][::-1]
    lines.insert(0, {"id": "E", "start": "汇", "end": "端", "share": 100})
    assert run(289, lines=lines).data["outlets"] == [["端", 50]]


def test_290_inconsistent_measurement_is_visible():
    assert run(290).data["readings"][0][2] == pytest.approx(9.80665)
    assert run(290, density=1400).data["review"] == ["P"]


def test_291_missing_both_sides_and_use_conflict():
    sheets = TASKS[291].example["sheets"]
    sheets[0]["service"] = "未定"
    data = run(291, sheets=sheets).data
    assert data["issues"] == 3
    assert [x[-1] for x in data["items"]] == ["用途冲突", "未入册", "未见图页"]


def test_292_undirected_and_branch():
    cores = TASKS[292].example["cores"]
    assert run(292).data["path"] == [["W1", "A", "B"], ["W2", "B", "C"]]
    cores.append({"id": "W3", "start": "B", "end": "D"})
    assert run(292, cores=cores).data["status"] == "分叉"


def test_293_origin_and_gap():
    d = run(293).data
    assert d["end_mm"] == 1604 and d["joints"][0][3:] == [1000, 1004, 1002]


def test_294_normalized_normal_and_transverse():
    assert run(294).data == {"axial_mm": 2, "radial_mm": 5, "opposition_error_deg": 0}


def test_295_no_extrapolation():
    a, b = run(295, scale=[10, -10]).data["samples"]
    assert a[2] == 0 and b[2] is None


def test_296_coverage_and_repeat():
    assert run(296).data == {
        "coverage_pct": 80,
        "unseen_mm": [[0, 10], [90, 100]],
        "excess_mm": 20,
    }


def test_297_abs_error_independent_of_return():
    d = run(297).data
    assert [d["max_abs_error"], d["max_hysteresis"]] == pytest.approx([0.4, 0.3])


def test_298_distance_weighted_closure():
    d = run(298).data
    assert d["misclosure_m"] == pytest.approx(0.04)
    assert [x[2] for x in d["levels"]] == pytest.approx([-0.01, -0.03])
    assert d["levels"][-1][-1] == pytest.approx(103)


def test_299_reserved_already_included():
    d = run(299).data
    assert d["capacity"] == 4 and d["limits"] == ["A"] and d["pick"][0][3] == 3


def test_300_escape_both_output_contexts():
    issues = TASKS[300].example["issues"]
    issues[0].update(id="=4+2", note="</title><script>alert(0)</script>")
    r = run(300, issues=issues)
    doc = ElementTree.fromstring(r.files["overlay.svg"])
    assert not doc.findall(".//{*}script") and len(doc.findall(".//{*}rect")) == 2
    assert issues[0]["note"] in doc.find(".//{*}title").text
    assert "'=4+2" in r.files["issues.csv"].decode("utf-8-sig")


INVALID = {
    251: {"depth": 36},
    252: {"bore": 24},
    253: {"bore": 20},
    254: {"left": 31},
    255: {"heights": [10, 9]},
    256: {"depth": 12},
    257: {"slit": 42},
    258: {"pitch": 8},
    259: {"floor": 26},
    260: {"count": 1},
    261: {
        "boxes": [
            TASKS[261].example["boxes"][0],
            TASKS[261].example["boxes"][1] | {"size": [0, 1, 1]},
        ]
    },
    262: {"radius": -1},
    263: {"first": [[1, 2, 3]] * 2},
    264: {"seconds": 0},
    265: {"pins": [{"id": "A", "diameter": 20}] * 2},
    266: {"target": 700},
    267: {"sections": TASKS[267].example["sections"][::-1]},
    268: {"limits": [11, 10]},
    269: {"readings": [1, 2, 3]},
    270: {"xyz": [[1, 2, 1], [2, 4, 3], [3, 6, 0]]},
    271: {"target": [100, 0]},
    272: {
        "bands": [
            {"um": 10, "coarse": 2, "fine": 2},
            {"um": 20, "coarse": 3, "fine": 1},
        ]
    },
    273: {"bins": [{"id": "A", "dry": 50, "top": 80, "lower": 110}]},
    274: {"assay": [50, 30]},
    275: {"filtrate": 45},
    276: {"grade": 10},
    277: {"idle": 70},
    278: {"range": [70, 90]},
    279: {"pairs": [TASKS[279].example["pairs"][0]] * 2},
    280: {"background": 2},
    281: {"flow": 0},
    282: {"links": [{"id": "L", "start": "池", "end": "未知", "volume": 10}]},
    283: {"radius": 120},
    284: {"runs": [{"id": "A", "od": 20, "layer": 0, "length": 10}]},
    285: {"hours": [-100, 100]},
    286: {
        "feeds": [
            TASKS[286].example["feeds"][0],
            {"id": "B", "kg": 25, "cp": 0, "temp": 4},
        ]
    },
    287: {
        "meters": [
            {"id": "A", "parent": "B", "kwh": 10},
            {"id": "B", "parent": "A", "kwh": 20},
        ]
    },
    288: {"loads": [{"id": "A", "kw": [1, 2]}, {"id": "B", "kw": [1, 2, 3]}]},
    289: {"lines": [{"id": "A", "start": "源", "end": "一", "share": 80}]},
    290: {"readings": [{"id": "P", "flow": 10, "head": 1, "input": 0}]},
    291: {"sheets": TASKS[291].example["sheets"] * 2},
    292: {"cores": [{"id": "W", "start": "A", "end": "A"}]},
    293: {"joints": []},
    294: {
        "ports": [
            TASKS[294].example["ports"][0],
            {"id": "B", "center": [0, 1, 0], "normal": [0, 0, 0]},
        ]
    },
    295: {"scale": [8, 8]},
    296: {"length": 80},
    297: {"fall": [{"reference": 5, "observed": 5}, {"reference": 0, "observed": 0}]},
    298: {"legs": [{"id": "A", "distance": 0, "dz": 2}]},
    299: {"stock": [{"id": "A", "each": 2, "on_hand": 4, "reserved": 5}]},
    300: {"page": [1600, 800]},
}
assert INVALID.keys() == TASKS.keys()


@pytest.mark.parametrize("step", INVALID)
def test_rejects_invalid_physical_or_table_input(step):
    with pytest.raises(ValueError):
        run(step, **INVALID[step])
