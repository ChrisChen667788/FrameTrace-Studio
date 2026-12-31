"""Fresh samples and independent numerical checks on the 50 industrial operators."""

import csv
import hashlib
import io
import json
import math
import struct
from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from frametrace.production_lab.core import checked_files, encode, validate
from frametrace.production_lab.industry import features

ITEMS = {f.step: f for f in features()}
assert list(ITEMS) == list(range(101, 151))


def run(step, **patch):
    f = ITEMS[step]
    params = f.example | patch
    expected = deepcopy(params)
    validate(f, params)
    result = f.run(params)
    assert params == expected
    encode(result.data)
    checked_files(result.files)
    assert result.summary
    return result


def table(data):
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))


def test_101_never_backfill_old_drawing():
    sheets = ITEMS[101].example["sheets"]
    sheets[1]["revision"] = 1
    result = run(101, sheets=sheets)
    assert result.data["drawings"] == [
        {"part": "A", "revision": 2, "unit": "mm", "missing": [2], "superseded": [1]}
    ]
    assert result.warnings


def test_102_convert_both_limits_and_escape_excel():
    result = run(102, labels=[{"id": "=A1", "callout": "1 +/- 0.01 in"}])
    assert result.data["mm"][0] == ["=A1", 25.4, 25.146, 25.654]
    assert table(result.files["dimensions.csv"])[1][0] == "'=A1"


def test_103_multiple_calibration_residuals():
    a = ITEMS[103].example["anchors"]
    a[1]["mm"] = 10.1
    x = run(103, anchors=a).data
    assert x["mm_per_px"] == pytest.approx(0.2004)
    assert x["residual_mm"] == pytest.approx([0.04, -0.08])


def test_104_shared_subassembly_order_independent():
    result = run(104, links=ITEMS[104].example["links"][::-1])
    assert result.data["demand"] == {"A": 3, "B": 6, "C": 27}
    assert table(result.files["purchase.csv"])[1:] == [["C", "27"]]


def test_105_bars_account_for_every_kerf():
    x = run(105).data
    assert len(x["bars"]) == 3
    assert 3 * 6000 == 2997 * 2 + 2000 * 3 + x["trim_mm"] + x["kerf_mm"]
    assert x["kerf_mm"] == 15


def test_106_preserve_removed_and_new_parts():
    actual = run(
        106, after=[{"id": "B", "revision": "1", "material": "合金", "qty": 3}]
    ).data["changes"]
    assert [(r["id"], r["qty_delta"]) for r in actual] == [("B", 3), ("P01", -2)]
    assert actual[1]["before"]["material"] == "钢"


def test_107_rigid_transform_not_a_scale():
    x = run(107).data
    assert x["shift_mm"] == pytest.approx([3, 4])
    assert x["degrees"] == pytest.approx(90)
    assert x["matrix"][0] == pytest.approx([0, -1, 3])


def test_108_off_origin_circle_and_missing_hole():
    x = run(108, centers=[[8, 8], [3, 13], [-2, 8]]).data
    assert x["center_mm"] == pytest.approx([3, 8])
    assert x["pcd_mm"] == pytest.approx(10)
    assert sorted(x["pitch_error_deg"]) == pytest.approx([-30, -30, 60])


def test_109_signed_stack_always_adds_tolerances():
    x = run(109).data
    assert (x["low_mm"], x["high_mm"]) == (0.2, 0.8)
    assert x["by_contribution"][0] == ["座", 0.2]


def test_110_decision_straddles_tolerance():
    source = ITEMS[110].example["readings"][0]
    x = run(
        110,
        readings=[
            source | {"id": str(i), "measured": v}
            for i, v in enumerate([50.07, 50.08, 49.86])
        ],
    )
    assert [r[2] for r in x.data["readings"]] == ["区间内", "需复测", "越界"]


@pytest.mark.parametrize(
    ("step", "volume"),
    [
        (111, math.pi * (32**2 - 11**2) * 40),
        (
            112,
            math.pi
            * ((45**2 - 10**2) * 44 - (45**2 - 40**2) * 8 - (45**2 - 38**2) * 10),
        ),
        (113, 120 * 80 * 16 - 2 * math.pi * (4**2 * 11 + 7**2 * 5)),
        (114, (140 * 85 - 2 * (math.pi * 6**2 + 12 * 36)) * 10),
        (115, 100 * 70 * 24 - (80 * 50 - 4 * 8**2 + math.pi * 8**2) * 17),
        (120, (240 * 120 - 70 * (80 + 88)) * 4),
    ],
)
def test_nominal_solid_readback_and_editable_files(step, volume, tmp_path):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader

    result = run(step)
    assert json.loads(result.files["parameters.json"]) == ITEMS[step].example
    assert json.loads(result.files["part.json"]) == result.data
    assert result.data["manufacturing_approved"] is False
    assert result.data["solids"] == 1
    path = tmp_path / "reopen.step"
    path.write_bytes(result.files["part.step"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == result.data["step_sha256"]
    reader = STEPControl_Reader()
    assert (
        reader.ReadFile(str(path)) == IFSelect_RetDone and reader.TransferRoots() == 1
    )
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(reader.OneShape(), g)
    assert g.Mass() == pytest.approx(volume, rel=1e-7)
    raw = result.files["part.glb"]
    magic, version, length, n, chunk = struct.unpack_from("<4sIII4s", raw)
    assert (magic, version, length, chunk) == (b"glTF", 2, len(raw), b"JSON")
    doc = json.loads(raw[20 : 20 + n])
    assert doc["accessors"][0]["count"] == result.data["mesh"]["vertices"]
    assert doc["meshes"][0]["primitives"]


def test_116_dxf_circle_count_phase_and_units():
    result = run(116, count=4, phase=90)
    dxf = result.files["drill.dxf"].decode().splitlines()
    assert dxf[dxf.index("$INSUNITS") + 2] == "4"
    assert dxf.count("CIRCLE") == 6
    assert result.data["centers"][0][1:] == pytest.approx([0, 55])
    assert len(table(result.files["drill.csv"])) == 5


def test_117_station_table_and_section():
    result = run(117)
    assert result.data["stations_mm"] == [0, 52, 68, 98]
    assert len(ET.fromstring(result.files["profile.svg"]).findall("{*}polygon")) == 1


def test_118_arc_lengths_equal_full_circumferences():
    result = run(118)
    a = math.radians(result.data["angle_deg"])
    assert result.data["outer_mm"] * a == pytest.approx(440 * math.pi)
    assert result.data["inner_mm"] * a == pytest.approx(250 * math.pi)
    assert result.files["cone.dxf"].count(b"ARC") == 2


def test_119_blank_cut_and_tangent_layers():
    result = run(119)
    length = 24 + math.pi / 2 * 3.84
    assert result.data["area_mm2"] == pytest.approx(24000 + 640 * length)
    raw = result.files["tray.dxf"].decode().splitlines()
    assert raw.count("CUT") == 12 and raw.count("TANGENT") == 4


def test_120_svg_title_never_markup():
    label = "</title><script>alert(1)</script>"
    result = run(120, windows=[{"id": label, "x": 12, "y": 12, "w": 80, "h": 40}])
    xml = ET.fromstring(result.files["front.svg"])
    assert not xml.findall(".//{*}script")
    assert xml.find(".//{*}title").text == label


def test_121_intersecting_axes_need_not_align():
    result = run(121, offset=0.05)
    assert result.data["line_gap_mm"] == pytest.approx(0)
    assert result.data["offset_mm"] == 0.1 and result.warnings


def test_122_matched_ring_uses_each_hole_once():
    data = run(122, cover=[[0, -16], [-20, 0], [0, 12]]).data
    assert data["rotation_deg"] == pytest.approx(-90)
    assert max(data["errors_mm"]) < 1e-8


def test_123_unordered_transform_hierarchy():
    result = run(123, nodes=ITEMS[123].example["nodes"][::-1])
    assert [r[-1] for r in result.data["world"][1]["world"]] == pytest.approx(
        [1, 4, 0, 1]
    )
    assert json.loads(result.files["transforms.json"])["unit"] == "mm"


def test_124_continuous_crossing_between_frames_and_tangent():
    assert run(124).data == {"interval": [0.2, 0.4], "overlap": True}
    assert run(124, bmin=[3, 1, 0], bmax=[4, 2, 1]).data == {
        "interval": [0.2, 0.4],
        "overlap": False,
    }
    assert run(124, move=[-10, 0, 0]).data["interval"] == []


def test_125_diametral_vs_radial():
    assert run(125).data["radial_mm"] == [0.005, 0.035]
    assert run(125, shaft=[21, 22]).data["class"] == "全过盈"


def test_126_thread_reach_excludes_unthreaded_segment():
    assert run(126).data["overlap_mm"] == 14
    assert run(126, thread=10, depth=12).data["overlap_mm"] == 8


def test_127_slide_local_not_global_range():
    assert run(127).data == {
        "leftmost_mm": 50,
        "rightmost_mm": 300,
        "negative_mm": 30,
        "positive_mm": 220,
    }


def test_128_kinematic_closure():
    data = run(128).data
    assert data["period_s"] == 0.5
    assert len(data["keys"]) == 49
    assert data["keys"][0][2:] == pytest.approx(data["keys"][-1][2:])
    for _, _, x, y, s, _ in data["keys"]:
        assert math.hypot(x - s, y) == pytest.approx(135)


def test_129_gear_sign_and_ratio():
    assert run(129).data["stages"][-1] == {"signed_ratio": "-1/9", "rpm": -160}


def test_130_explosion_parallel_then_inverse():
    parts = ITEMS[130].example["parts"]
    parts.append({"id": "左", "after": [], "vector": [5, 0, 0], "duration": 25})
    result = run(130, parts=parts).data
    assert result["end_frame"] == 42
    for a, b in zip(result["disassembly"], reversed(result["reassembly"]), strict=True):
        assert a["start"] + b["end"] == 42
        assert all(
            u == -v
            for u, v in zip(a["translation_mm"], b["translation_mm"], strict=True)
        )


def test_131_wet_mass_weighting():
    x = run(131).data
    assert x == {"dry_t": 87, "water_t": 13, "blended_moisture_pct": 13}


def test_132_density_separates_mass_and_volume():
    x = run(132).data
    assert [x["dry_kg_h"], x["liquid_kg_h"]] == [70000, 75000]
    assert x["solid_volume_pct"] == 25
    assert x["solid_mass_pct"] == pytest.approx(70000 * 100 / 145000)


def test_133_grade_recovery_and_yield_differ():
    x = run(133).data
    assert x["yield_pct"] == 40 and x["recovery_pct"] == 94
    assert x["recovered_t_h"] + x["loss_t_h"] == pytest.approx(40)


def test_134_mass_closure_cannot_hide_grade_error():
    assert not run(134).data["failed"]
    streams = ITEMS[134].example["streams"]
    streams[-1]["grade"] = 7
    result = run(134, streams=streams)
    assert result.data["failed"] == ["target", "gangue"]
    assert result.data["residual_t_h"]["target"] == pytest.approx(-0.72)


def test_135_gross_return_not_ratio_to_fresh():
    x = run(135).data
    assert x["gross_t_h"] == 250 and x["returned_t_h"] == 150
    assert run(135, reported=60).warnings


def test_136_log_interpolation_and_exact_measurement():
    assert run(136).data["micron"] == pytest.approx(100)
    assert run(136, target=60).data["measured"] is True


def test_137_dilution_direction():
    assert run(137).data["water_delta_t_h"] == 25
    out = run(137, target=80)
    assert out.data["water_delta_t_h"] == -37.5 and out.warnings


def test_138_time_weighted_stock():
    x = run(138).data
    assert x["residual_kg"] == 0 and x["predicted_kg"] == 630
    assert x["trajectory"][1][2] == 590


def test_139_fifo_blend_and_unconsumed_fraction():
    x = run(139).data
    assert x["grade_pct"] == 38 and [e["left_t"] for e in x["ledger"]] == [0, 50]


def test_140_stream_graph_and_xml():
    edges = ITEMS[140].example["lines"]
    edges[1]["end"] = "<精矿>"
    out = run(140, lines=edges)
    assert out.data["sequence"].index("给料") < out.data["sequence"].index("分选")
    assert out.data["in_out_t_h"]["分选"] == [100, 100]
    assert "<精矿>" in "".join(ET.fromstring(out.files["flowsheet.svg"]).itertext())


def test_141_rollover_average_power():
    x = run(141).data
    assert x["intervals"] == [[0, 15, 15, 60]]


def test_142_hourly_tariff():
    x = run(142).data
    assert x["total_yuan"] == 584 and x["total_kwh"] == 800
    assert x["average_price"] == 0.73
    assert run(142, hours=[0] * 24).data["average_price"] is None


def test_143_detect_double_scaling():
    assert run(143).data["primary_kwh"] == 200000
    x = run(143, primary=True).data
    assert x["primary_kwh"] == 50 and x["discrepancy_kwh"] == 199950


def test_144_sliding_window_and_tie():
    assert run(144).data["peak_kw"] == 60
    assert run(144).data["window_starts_min"] == [5]
    assert run(144, energy=[2, 2, 2, 2]).data["window_starts_min"] == [0, 5]


def test_145_leading_and_lagging_signs():
    lag = run(145).data
    assert lag["kva"] ** 2 == pytest.approx(60**2 + lag["kvar"] ** 2)
    assert run(145, kind="lead").data["kvar"] == -lag["kvar"] < 0


def test_146_similarity_powers():
    assert run(146).data["estimates"][0] == [750, 50, 8, 2.5]


def test_147_energy_residual_and_warning():
    assert run(147).data["released_kw"] == 840
    new = run(147, cold=ITEMS[147].example["cold"] | {"outlet": 36})
    assert new.data["residual_kw"] == pytest.approx(-84) and new.warnings


def test_148_heat_unit_conversion():
    x = run(148).data
    assert x["gross_efficiency_pct"] == 36 and x["net_efficiency_pct"] == 34.2
    assert x["net_rate_kj_kwh"] == pytest.approx(1000000 / 95)


def test_149_outages_merge_once():
    x = run(149).data
    assert x["intervals"] == [[30, 90]] and x["reference_kwh"] == 600


def test_150_source_trace_excluded_from_subtitle():
    x = run(150).files
    cue = x["metrics.vtt"].decode()
    assert "00:00:00.000 --> 00:00:04.000" in cue and "95 MWh" in cue
    assert "示例日报" not in cue and "示例日报 A3" == table(x["trace.csv"])[1][-1]


ERRORS = {
    101: {"sheets": [ITEMS[101].example["sheets"][0]] * 2},
    102: {"labels": [{"id": "D1", "callout": "3.2 ± 0.1"}]},
    103: {"anchors": [{"start": [0, 0], "end": [12, 0], "mm": d} for d in (3, 5)]},
    104: {
        "links": [
            {"parent": "A", "child": "B", "qty": 5},
            {"parent": "B", "child": "A", "qty": 2},
        ]
    },
    105: {"stock": 2997},
    106: {"after": ITEMS[106].example["before"] * 2},
    107: {"pairs": ITEMS[107].example["pairs"][:1] * 2},
    108: {"centers": [[0, 1], [1, 2], [2, 3]]},
    109: {"chain": [{"id": "Y", "sign": 0, "dimension": "4 ± 0 mm"}]},
    110: {"readings": [ITEMS[110].example["readings"][0] | {"uncertainty": -1}]},
    111: {"offset": [21, 0]},
    112: {
        "grooves": [{"z": 6, "width": 8, "depth": 5}, {"z": 13, "width": 2, "depth": 2}]
    },
    113: {"xy": [[0, 1], [1, 1]]},
    114: {"pitch": 12},
    115: {"radius": 25},
    116: {"count": 48},
    117: {"bore": 24},
    118: {"small": 440},
    119: {"k": -0.1},
    120: {
        "windows": [
            {"id": "A", "x": 10, "y": 10, "w": 30, "h": 40},
            {"id": "B", "x": 20, "y": 20, "w": 50, "h": 30},
        ]
    },
    121: {"u": [0, 0, 0]},
    122: {"cover": [[1, 0], [0, 2]]},
    123: {
        "nodes": [
            ITEMS[123].example["nodes"][0],
            {
                "id": "B",
                "parent": "B",
                "shift": [0, 0, 0],
                "axis": [1, 0, 0],
                "degrees": 0,
            },
        ]
    },
    124: {"amin": [1, 1, 1]},
    125: {"hole": [22, 20]},
    126: {"thread": 40},
    127: {"start": 39},
    128: {"rod": 40},
    129: {"stages": [{"driver": 3.5, "driven": 10, "mesh": "external"}]},
    130: {"parts": [{"id": "A", "after": ["B"], "vector": [1, 0, 0], "duration": 12}]},
    131: {"lots": [{"lot": "A", "wet": 10, "moisture": 100}]},
    132: {"slurry": 3050},
    133: {"tail": 40},
    134: {
        "streams": [
            {"id": "A", "direction": "in", "slurry": 100, "solids": 0, "grade": 1},
            {"id": "B", "direction": "out", "slurry": 100, "solids": 0, "grade": 0},
        ]
    },
    135: {"return_pct": 100},
    136: {"passing": [{"micron": 45, "pct": 80}, {"micron": 80, "pct": 80}]},
    137: {"target": 0},
    138: {
        "rates": [
            {"seconds": 0, "inlet": 0, "outlet": 10},
            {"seconds": 10, "inlet": 10, "outlet": 0},
        ],
        "start_kg": 5,
    },
    139: {"take": 151},
    140: {
        "lines": [
            {"id": "F", "start": "A", "end": "B", "dry": 100},
            {"id": "T", "start": "B", "end": "A", "dry": 100},
        ]
    },
    141: {
        "readings": [
            {"minute": 0, "counter": 100, "wraps": 0},
            {"minute": 15, "counter": 10, "wraps": 0},
        ]
    },
    142: {
        "bands": [
            {"name": "A", "start": 0, "end": 12, "price": 0.1},
            {"name": "B", "start": 11, "end": 24, "price": 0.2},
        ]
    },
    143: {"ct": [200, 0]},
    144: {"window": 12},
    145: {"power": 70},
    146: {"speed": 0},
    147: {"hot": ITEMS[147].example["hot"] | {"outlet": 90}},
    148: {"aux": 100},
    149: {"events": [{"id": "E", "start": 1400, "end": 1450}]},
    150: {"shots": [{"id": "S1", "start": 0, "end": 20, "fact": "missing"}]},
}


@pytest.mark.parametrize("step", list(ERRORS))
def test_industry_rejects_invalid_case(step):
    with pytest.raises(ValueError):
        run(step, **ERRORS[step])
