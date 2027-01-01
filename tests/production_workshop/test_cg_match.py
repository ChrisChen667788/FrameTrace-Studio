import pytest

from frametrace.fusion import sha
from tools.cg_match import BOXES, gallery, rows, sample_views


def test_readings():
    lit = {"observed_srgb_hex": "#797A7D"}
    before = {"patches": {"drum": lit, "drum2": lit}}
    readings = rows(
        before, {"239": [{"observed_srgb_hex": "#A59B92"}], "240": [{"valid": False}]}
    )
    assert readings[0][-2:] == [-4, 122]
    assert readings[2][-2:] == [19, 155]
    assert readings[-1][1:] == [None, None, None]
    doc = gallery({"samples": readings})
    assert "裁剪过多" in doc and "自动改写" in doc
    with pytest.raises(ValueError):
        rows(before, {"240": [{"observed_srgb_hex": '#AAAAAA;"><script>'}]})


def test_clip(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    movie = tmp_path / "clip.mp4"
    movie.write_bytes(b"fixture")

    def frame(*args, **kwargs):
        return bytes([88, 109, 120]) * (128 * 96) * 2 + bytes(128 * 96 * 3)

    monkeypatch.setattr("tools.cg_match.subprocess.check_output", frame)
    data = sample_views(movie, sha(movie))
    assert len(data["238"]) == len(BOXES) == 3
    assert data["239"][1]["valid"]
    assert not data["240"][0]["valid"]
    with pytest.raises(ValueError):
        sample_views(movie, "wrong")
