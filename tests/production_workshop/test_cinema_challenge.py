"""Fault injection protocol and score checks, no Blender or inference required."""

import json

import pytest
from PIL import Image

from tools import cinema_challenge as c


def report(label):
    return {
        "frames": [{"boxes": [{"label": label}]}],
        "proposal": {"decision": "inspect"},
    }


def test_repeated_control_flag_is_not_a_new_detection():
    reports = {name: report(label) for name, label in c.EXPECT.items()}
    reports["control"] = report("plastic")
    reports["geometry"] = None
    reports["composition"] = report("cropped")
    s = c.score(reports)
    assert (s["hits"], s["new_hits_vs_control"], s["interventions"]) == (2, 1, 4)
    assert s["valid"] == 4
    assert s["cases"]["control"]["hit"] is None
    assert not s["cases"]["geometry"]["hit"]
    assert not s["cases"]["composition"]["hit"]
    reports["control"] = None
    assert c.score(reports)["new_hits_vs_control"] is None
    del reports["geometry"]
    with pytest.raises(ValueError):
        c.score(reports)


@pytest.mark.parametrize(
    "case,truth",
    [
        (
            "geometry",
            {"bounds_2d": [0, 0, 1, 1], "triangle_pairs": 0, "blade_faces": 1},
        ),
        (
            "geometry",
            {"bounds_2d": [0, 0, 0, 1], "triangle_pairs": 50, "blade_faces": 1},
        ),
        ("material", {"before": 0.95, "after": 0.3}),
        ("composition", {"before": 3.58, "after": 0.27}),
        ("lighting", {"before": -1.65, "after": 6.35}),
    ],
)
def test_bad_fixture_is_not_a_model_miss(case, truth):
    weak = {"changed_fraction": 0.2, "edge_mean": 50, "white_fraction": 0.02}
    assert not c._verify(case, truth, weak, weak)
    assert not c._verify(case, truth, weak | {"changed_fraction": 0}, weak)


def trial(root):
    c.save(
        root / "protocol.json",
        {
            "expected": c.EXPECT,
            "worker": c.digest(c.WORKER),
            "prompt": c.prompt("rotor"),
        },
    )
    doc = {}
    for idx, case in enumerate(c.EXPECT):
        frame = root / case / "frame.png"
        frame.parent.mkdir()
        Image.new("RGB", (640, 360), (idx, 0, 0)).save(frame)
        doc[case] = {"sha256": c.digest(frame)}
    c.save(root / "verified.json", doc)


def test_one_attempt_all_five_no_raw_model_errors_saved(monkeypatch, tmp_path):
    trial(tmp_path)
    calls = []

    def check(shot, paths, *, ollama):
        assert shot == "rotor" and ollama == "local"
        (path,) = paths
        case = path.parent.name
        calls.append(case)
        if case == "material":
            raise ValueError("private")
        doc = report("defocus")
        doc["frames"][0]["sha256"] = c.digest(path)
        return doc

    monkeypatch.setattr(c, "review", check)
    s = c.examine(tmp_path, "local")
    assert s["hits"] == 1 and s["new_hits_vs_control"] == 0
    assert s["valid"] == 4
    assert "private" not in (tmp_path / "material" / "failure.json").read_text()
    assert json.loads((tmp_path / "results.json").read_bytes()) == s
    with pytest.raises(FileExistsError):
        c.examine(tmp_path, "local")
    assert calls == list(c.EXPECT)


def test_modified_last_case_blocks_entire_set_before_dispatch(monkeypatch, tmp_path):
    trial(tmp_path)
    (tmp_path / "lighting" / "frame.png").write_bytes(b"wrong")
    monkeypatch.setattr(c, "review", lambda *a, **kw: pytest.fail("unexpected request"))
    with pytest.raises(ValueError):
        c.examine(tmp_path, "local")
    assert not (tmp_path / "trial.json").exists()
