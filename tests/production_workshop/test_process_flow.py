import os
from decimal import Decimal
from glob import glob
from pathlib import Path

import pytest
from PIL import ImageChops

from tools import process_flow as flow


def test_cyclone_phase_balance_and_return():
    streams = flow.rates()
    assert streams == {
        "feed": ("100", "40", "60"),
        "under": ("40", "28", "12"),
        "over": ("60", "12", "48"),
    }
    for data in streams.values():
        assert Decimal(data[1]) + Decimal(data[2]) == Decimal(data[0])
    for i in range(3):
        assert Decimal(streams["feed"][i]) == Decimal(streams["under"][i]) + Decimal(
            streams["over"][i]
        )


@pytest.mark.parametrize("edit", ["quantity", "tiny_residual", "rename", "phase"])
def test_refuses_broken_teaching_data(monkeypatch, edit):
    table = flow.example()
    row = table["streams"][1]
    if edit == "quantity":
        row["kg_s"] = "41"
    if edit == "tiny_residual":
        row["kg_s"] = "40.001"
    if edit == "rename":
        row["id"] = "other"
    if edit == "phase":
        row["solids_pct"] = "52"
    monkeypatch.setattr(flow, "example", lambda: table)
    with pytest.raises(ValueError):
        flow.frame(0, "not-read")


@pytest.mark.parametrize("i", [-1, 120, 0.5, True, "42"])
def test_bounded_index(i):
    with pytest.raises(ValueError, match="帧号"):
        flow.frame(i, "not-read")


def test_nonzero_arclength_and_continuity():
    guides = ((0, 0), (25, 0), (25, 78), (44, 78))
    pts, dist = flow._route(guides)
    assert pts[0] == guides[0] and pts[-1] == guides[-1]
    assert len(dist) == len(pts)
    assert dist[0] == 0 and dist[-1] < 25 + 78 + 19
    assert all(dist[i] > dist[i - 1] for i in range(1, len(dist)))


def test_three_frames_change_each_equipment_with_steady_labels():
    candidates = [
        os.getenv("FT_PINGFANG_TTC", ""),
        "/System/Library/Fonts/PingFang.ttc",
        *glob("/System/Library/AssetsV2/*/*/AssetData/PingFang.ttc"),
    ]
    font = next((p for p in candidates if p and Path(p).is_file()), None)
    if not font:
        pytest.skip("PingFang.ttc required for native lettering check")
    a, b, c = [flow.frame(i, font) for i in (0, 59, 119)]
    assert all(im.size == (1280, 720) and im.mode == "RGB" for im in (a, b, c))
    assert a.tobytes() == flow.frame(0, font).tobytes()
    for end in (b, c):
        diff = ImageChops.difference(a, end)
        assert not diff.crop((0, 0, 1280, 114)).getbbox()
        assert not diff.crop((0, 610, 1280, 720)).getbbox()
        for area in [
            (180, 310, 300, 420),
            (651, 269, 757, 384),
            (998, 323, 1190, 420),
            (110, 544, 366, 573),
            (900, 156, 1050, 178),
        ]:
            assert diff.crop(area).getbbox()
