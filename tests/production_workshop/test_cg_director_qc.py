"""Policy, negative controls and fault injection for the offline side comparison."""

import json

import pytest

from frametrace.cg_director_qc import SIDES, covered, inspect_side, order_evidence
from frametrace.cg_render import digest
from frametrace.fusion import NAMES, moment, sha
from tools.cg_director_qc import board, thumbnail, trials


def test_no_jump_between_cameras():
    assert covered(239) == []
    assert covered(240) == covered(241) == [(239, 240)]
    assert covered(264) == [(239, 240), (241, 242)]
    assert covered(1440) == list(SIDES)
    for pair in ((240, 241), (240, 239), (239, 241), (239.0, 240)):
        with pytest.raises(ValueError):
            inspect_side(pair, None, None, None, None)
    for n in (0, True, 1441):
        with pytest.raises(ValueError):
            covered(n)


@pytest.fixture
def pair():
    np = pytest.importorskip("numpy")
    a = np.full((72, 128, 3), 128, dtype="u1")
    b = a.copy()
    b[:8, :8:2] = 132
    b[:8, 1:8:2] = 124
    assert a.mean() == b.mean()
    return a, b


def test_near_shift_equal_mean(pair):
    a, b = pair
    assert order_evidence(pair, pair)["verdict"] == "aligned"
    assert order_evidence((b, a), pair)["verdict"] == "swapped"
    assert order_evidence((b, b), pair)["verdict"] == "repeated"
    assert order_evidence((a, a), (a, a))["verdict"] == "indeterminate"
    assert order_evidence((a + 80, b), pair)["verdict"] == "unmatched"
    with pytest.raises(ValueError):
        order_evidence((b[:18], b), pair)


def test_correct_temporal_change_in_both_controls(pair, tmp_path):
    native = [v[:, :, 0].astype("<u2") * 4 for v in pair]
    row = inspect_side((241, 242), native, pair, pair, pair)
    assert not row["review"]
    assert row["shutter"] == [0, 0.36]
    board(tmp_path, [(row, pair, pair, pair)])
    html = (tmp_path / "index.html").read_text()
    assert html.count("<img ") == 6 and "<script" not in html and "https:" not in html
    assert len(list(tmp_path.glob("*.png"))) == 6


def test_reference_only_change_cannot_be_outvoted(pair):
    a, b = pair
    native = [v[:, :, 0].astype("<u2") * 4 for v in pair]
    no_flash = b.copy()
    b[8:16, 16:24] += 19
    native[1][8:16, 16:24] += 76
    out = inspect_side((239, 240), native, pair, pair, (a, no_flash))
    assert out["review"] and not out["native_count"]
    assert out["reference_count"] == 1
    assert out["regions"][0]["xywh"] == [16, 8, 8, 8]
    assert out["regions"][0]["flags"] == ["drift"]
    assert not inspect_side((239, 240), native, pair, pair, pair)["review"]


def test_raw_texture_loss_not_visible_in_thumbnails(pair):
    native = [v[:, :, 0].astype("<u2") * 4 for v in pair]
    native[0][8:16, 16:24:2] += 80
    native[0][8:16, 17:24:2] -= 80
    out = inspect_side((239, 240), native, pair, pair, pair)
    assert out["review"] and out["opposing_motion_count"] == 1
    assert out["native_count"] == out["reference_count"] == 0
    assert out["regions"][0]["opposing_motion_mad10"] == 80
    assert out["regions"][0]["flags"] == ["texture"]


def test_blur_and_native_or_order_alerts_persist(pair):
    a, b = pair
    flat = a.copy()
    a[8:16, 16:24:2] += 18
    a[8:16, 17:24:2] -= 18
    native = [v[:, :, 0].astype("<u2") * 4 for v in pair]
    native[1][24:32, 16:24] += 130
    result = inspect_side((239, 240), native, pair, (b, a), (flat, b))
    assert result["review"] and result["order"]["verdict"] == "swapped"
    assert (
        result["native_count"] == 1
        and result["reference_count"] == 1
        and not result["overlap_count"]
    )
    assert [r["flags"] for r in result["regions"]] == [["texture"], ["native"]]


def test_pin_and_manifest_must_match(tmp_path):
    rows = [
        {
            "frame": f,
            "camera": NAMES[moment(f)[0]],
            "a": {
                "ctrl": {"gains": [1, 1, 1], "saturation": 1},
                "transform": {"view": "AgX", "display": "sRGB"},
            },
        }
        for side in SIDES
        for f in side
    ]
    proof = tmp_path / "proof.json"

    def save():
        proof.write_text(
            json.dumps(
                {
                    "id": digest(rows),
                    "prefix": 264,
                    "frames": rows,
                    "samples": 16,
                    "signed_off": False,
                }
            )
        )
        return sha(proof)

    pin = save()
    assert trials(tmp_path, pin)[2] == [(239, 240), (241, 242)]
    rows[0]["camera"] = "motor"
    wrong = save()
    for key in (pin, wrong):
        with pytest.raises(ValueError):
            trials(tmp_path, key)
    rows[0]["camera"] = "floor"
    rows[1], rows[0] = rows[0], rows[1]
    with pytest.raises(ValueError):
        trials(tmp_path, save())


def test_png_tampering(tmp_path):
    pytest.importorskip("numpy")
    f = tmp_path / "239-a.png"
    f.write_bytes(b"diff")
    row = {"frame": 239, "a": {"name": f.name, "sha": "0" * 64}}
    with pytest.raises(ValueError, match="参考图片损坏"):
        thumbnail(tmp_path, row, "a")
    row["a"]["sha"] = sha(f)
    row["a"]["name"] = "../239-a.png"
    with pytest.raises(ValueError, match="参考图片损坏"):
        thumbnail(tmp_path, row, "a")
