import os
from pathlib import Path

import pytest

from frametrace.cg_negative import view_pixels
from frametrace.fusion import CUTS, NAMES, moment
from tools.cg_trials import settings, within_shot


def test_only_within_camera():
    records = [
        {
            "camera": NAMES[moment(f)[0]],
            "frame": f,
            "a": {"luma": 100 if f < n else 1},
            "b": {"luma": 90 if f < n else 5},
        }
        for n in CUTS[1:]
        for f in range(n - 2, n + 2)
    ]
    assert len(within_shot(records)) == 10
    assert all(p["delta"] == {"a": 0, "b": 0} for p in within_shot(records))
    with pytest.raises(ValueError):
        within_shot(records[:-1])
    records[5]["camera"] = "floor"
    with pytest.raises(ValueError):
        within_shot(records)
    with pytest.raises(ValueError):
        within_shot(records[::-1])


def test_ab():
    m = {
        "camera": "motor",
        "frame": 241,
        "ev": -1.47,
        "gamma": 1,
        "view": "AgX",
        "display": "sRGB",
    }
    assert settings(m, 241, False)["ev"] == -1.47
    assert settings(m, 241, True) == settings(m | {"frame": 480}, 480, True)
    for k in [{"camera": "floor"}, {"gamma": 0.45}, {"frame": 242}, {"display": "x"}]:
        with pytest.raises(ValueError):
            settings(m | k, 241, True)


def test_scene_look():
    np = pytest.importorskip("numpy")
    pytest.importorskip("PyOpenColorIO")
    if not os.getenv("CFG"):
        pytest.skip("set CFG to the Blender OCIO config")
    cfg = Path(os.environ["CFG"])
    x = np.array([[[0.01, 0.06, 0.3], [0.9, 2.0, 0.125]]], dtype="f")
    a, _ = view_pixels(x, cfg)
    look = "AgX - Medium High Contrast"
    b, metadata = view_pixels(x, cfg, look=look)
    assert metadata["look"] == look and not np.array_equal(a, b)
    with pytest.raises(ValueError):
        view_pixels(x, cfg, look="AgX - undefined")
    with pytest.raises(ValueError):
        view_pixels(x, cfg, view="Standard", look=look)


def test_no_cross_cut_recovery():
    from tools.cg_inventory import gaps

    assert len(gaps({})) == 60
    assert gaps(set(range(1, 1441))) == []
    taken = {3, 4, 16, 235, 542, 959, 960, 1390}
    spans = gaps(taken, 17)
    assert all(moment(a)[0] == moment(b)[0] and 0 <= b - a < 17 for a, b in spans)
    assert [n for a, b in spans for n in range(a, b + 1)] == [
        n for n in range(1, 1441) if n not in taken
    ]
    with pytest.raises(ValueError):
        gaps({}, 0)


def test_grade_rejects_diagnostics():
    from tools.cg_inventory import classify

    cfg = {"blend": "p", "physics": "s", "map": "m", "spp": 32}
    job = cfg | {
        "samples": 32,
        "width": 3840,
        "height": 2160,
        "denoise": True,
        "driver": "d",
    }
    assert classify(cfg, job, "d")
    for key, value in (
        ("samples", 1),
        ("width", 320),
        ("height", 1080),
        ("denoise", False),
    ):
        assert not classify(cfg, job | {key: value}, "d")
    for key in ("blend", "physics", "map", "driver"):
        with pytest.raises(ValueError):
            classify(cfg, job | {key: "x"}, "d")
