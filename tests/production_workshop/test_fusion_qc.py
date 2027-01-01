import json
from copy import deepcopy

import pytest

from frametrace.fusion_qc import check


def row(n=1, **values):
    return {
        "frame": n,
        "view": "筒体",
        "visible": 3,
        "projected": 4,
        "total": 5,
        "depth_m": [3.0, 4.0, 2.0, 8.0],
        "error_m": 1e-6,
        "min_gap_m": -0.006,
    } | values


def test_two_cameras_do_not_carry_motion_across_the_cut():
    rows = [
        row(),
        row(2, min_gap_m=-0.007),
        row(3, view="近景", total=54, depth_m=[0.1], error_m=1e-5),
    ]
    original = deepcopy(rows)
    report = check(rows, [1, 3])
    assert rows == original
    assert report["passed"] and report["status"] == "clear"
    assert not report["issues"] and report["human_review"] and not report["signed_off"]
    assert report["model_calls"] == 0
    assert report["samples"][0]["depth_median_m"] == 3.5
    assert report["shots"][0]["end"] == 2 and report["shots"][1]["start"] == 3
    stats = report["summary"]
    assert (stats["min_gap_frame"], stats["max_error_frame"]) == (2, 3)
    assert (stats["depth_samples"], stats["depth_min_m"], stats["depth_max_m"]) == (
        9,
        0.1,
        8.0,
    )
    assert json.loads(json.dumps(report, allow_nan=False)) == report
    report["limits"]["max_error_m"] = 5
    assert not check([row(error_m=0.2)], [1])["passed"]


def test_forward_and_backward_occlusion_and_depth_jump():
    rows = [row(), row(2, visible=0, depth_m=[]), row(3), row(4, depth_m=[0.2])]
    result = check(rows, [1])
    assert not result["passed"] and result["status"] == "blocked"
    assert result["summary"]["blocked_frames"] == 1
    assert result["summary"]["depth_frames"] == 3
    assert result["summary"]["issue_frames"] == 3
    assert [(v["frame"], v["code"]) for v in result["issues"]] == [
        (2, "no_depth_hits"),
        (2, "fully_occluded"),
        (2, "visibility_step"),
        (3, "visibility_step"),
        (4, "depth_step"),
    ]
    assert check([row(depth_m=[])], [1])["summary"]["depth_min_m"] is None


def test_median_robustness_and_review_with_soft_warnings():
    report = check(
        [
            row(depth_m=[1, 1, 3]),
            row(2, depth_m=[1, 1, 1000]),
            row(3, depth_m=[3], visible=1, projected=1),
        ],
        [1],
    )
    assert report["passed"] and report["status"] == "inspect"
    assert report["summary"]["review_frames"] == 1
    assert [x["code"] for x in report["issues"]] == ["depth_step", "projection_step"]
    assert all(x["frame"] == 3 and x["level"] == "review" for x in report["issues"])


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"min_gap_m": -0.0070001}, "excess_overlap"),
        ({"visible": 0, "projected": 0}, "out_of_frame"),
        ({"total": 6}, "subject_count_changed"),
        ({"error_m": 0.00001001}, "cache_drift"),
    ],
)
def test_diagnostics(change, code):
    report = check([row(), row(2, **change)], [1])
    assert report["issues"][0]["code"] == code
    assert report["summary"]["blocked_frames"] == 1
    assert report["shots"][0]["blocked_frames"] == 1


@pytest.mark.parametrize(
    "cuts", [[], [0], [True], [1, 1], [1, 3, 2], [1, 4], [1, 2.0], None, "12"]
)
def test_bad_cuts(cuts):
    with pytest.raises(ValueError):
        check([row(), row(2), row(3)], cuts)


@pytest.mark.parametrize(
    "rows",
    [
        None,
        [],
        [None],
        [{}],
        [row(2)],
        [row(), row()],
        [row(True)],
        [row(), row(2, view="跳切")],
        [row(view="\n")],
        [row(view=" ")],
        [row(total=0)],
        [row(total=3)],
        [row(visible=True)],
        [row(visible=5)],
        [row(visible=-1)],
        [row(projected=4.0)],
        [row(error_m=-0.2)],
        [row(error_m=False)],
        [row(min_gap_m=float("nan"))],
        [row(depth_m=None)],
        [row(depth_m=[0])],
        [row(depth_m=[-4])],
        [row(depth_m=[float("inf")])],
        [row(depth_m=[10**350])],
        [row(depth_m=[True])],
        [row(error_m=float("nan"))],
    ],
)
def test_malformed_rows(rows):
    with pytest.raises(ValueError):
        check(rows, [1])


def test_exterior_ids_are_separate_from_particle_gaps():
    exterior = row(subject_set="assembly_anchors", min_gap_m=None)
    report = check([exterior, row(2)], [1, 2])
    assert report["shots"][0]["min_gap_m"] is None
    assert report["shots"][0]["min_gap_frame"] is None
    assert report["summary"]["gap_frames"] == 1
    assert report["summary"]["min_gap_frame"] == 2
    with pytest.raises(ValueError):
        check([exterior, row(2)], [1])
    for invalid in (
        row(min_gap_m=None),
        row(subject_set="assembly_anchors"),
        row(subject_set="wrong"),
        {k: v for k, v in exterior.items() if k != "min_gap_m"},
    ):
        with pytest.raises(ValueError):
            check([invalid], [1])


def test_merge_complete_timeline_and_reject_swapped_or_inconsistent_inputs(tmp_path):
    import runpy
    from pathlib import Path

    program = Path(__file__).resolve().parents[2] / "examples/fusion-preview/join.py"
    inspect = runpy.run_path(str(program))["inspect"]
    geometry, depth = tmp_path / "geometry.json", tmp_path / "depth.jsonl"
    names = ("floor", "motor", "inside", "impact", "current", "return")
    scenes, lines = [], []
    for n in range(1, 1441):
        interior = 481 <= n <= 1200
        scenes.append(
            {
                "frame": n,
                "view": names[(n - 1) // 240],
                "error_m": 1e-6,
                "min_gap_m": -0.001 if interior else None,
            }
        )
        lines.append(
            json.dumps(
                {
                    "frame": n,
                    "depth_m": [10.2],
                    "visible": 4,
                    "projected": 7,
                    "total": 54 if interior else 13,
                }
            )
        )
    geometry.write_text(json.dumps(scenes))
    depth.write_text("\n".join(lines))
    report = inspect(geometry, depth)
    assert report["status"] == "clear"
    assert report["summary"]["gap_frames"] == 720
    assert report["summary"]["depth_frames"] == 1440
    assert report["cuts"] == [1, 241, 481, 721, 961, 1201]
    for bad in (
        lines[:-1],
        [lines[1], lines[0], *lines[2:]],
        [lines[0].replace("13", "54"), *lines[1:]],
        ['{"frame":1,' + lines[0][1:], *lines[1:]],
        [lines[0].replace("[10.2]", json.dumps([1] * 2305)), *lines[1:]],
        [lines[0].replace("depth_m", "bad"), *lines[1:]],
    ):
        depth.write_text("\n".join(bad))
        with pytest.raises(ValueError):
            inspect(geometry, depth)
    depth.write_text("\n".join(lines))
    scenes[480]["min_gap_m"] = None
    geometry.write_text(json.dumps(scenes))
    with pytest.raises(ValueError):
        inspect(geometry, depth)
