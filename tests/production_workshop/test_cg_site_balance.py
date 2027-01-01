import pytest

from tools.cg_site_balance import boxes, choose, measure


def test_unseen_box_does_not_pick_look():
    options = {-4: [0, 0, 100], 0: [6, 7, 1], 4: [4, 5, 8]}
    out = choose(options, [-1, 1, 1])
    assert out["step"] == -4 and out["check_error"] == [0, 99]
    assert choose(options, [-1, 1, 100])["step"] == -4
    assert choose({0: [1, 1, 0], 2: [1, 1, 2]}, [1, 1, 3])["step"] == 0


def test_regions_exclude_reused_pixels():
    np = pytest.importorskip("numpy")
    x = np.zeros((48, 64, 3), np.uint8)
    x[:, :36, 0] = 190
    x[:, 36:, 2] = 70
    assert measure(x, [(0, 0, 18, 48), (18, 0, 36, 48), (18, 0, 50, 48)]) == [
        190,
        190,
        -70,
    ]
    with pytest.raises(ValueError):
        measure(x, [(0, 0, 32, 48)] * 3)


def test_region_scale():
    photo = {"size": [480, 270], "regions": [{"box": [30, 30, 90, 90]}] * 3}
    assert boxes(photo, 320, 180) == [(20, 20, 60, 60)] * 3
    with pytest.raises(ValueError):
        boxes(photo | {"regions": photo["regions"][:2]}, 320, 180)
    photo["regions"][0]["box"][0] = -1
    with pytest.raises(ValueError):
        boxes(photo, 320, 180)
