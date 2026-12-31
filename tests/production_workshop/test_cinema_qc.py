import hashlib
import json
import shutil
import subprocess
from fractions import Fraction

import pytest
from PIL import Image

from frametrace import cinema_qc as qc


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("需要本机 ffmpeg、ffprobe")
    root = tmp_path_factory.mktemp("cinema")
    paths = []
    for i, value in enumerate((100, 100, 100, 0, 255, 0)):
        image = Image.new("RGB", (320, 180), (value,) * 3)
        if i == 1:
            image.paste((180,) * 3, (120, 36, 160, 72))
        path = root / f"{i:02d}.png"
        image.save(path)
        paths.append(path)
    movie = root / "private-name.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-framerate",
            "24",
            "-i",
            root / "%02d.png",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "15",
            "-metadata:s:v:0",
            "handler_name=private-name",
            movie,
        ],
        check=True,
        timeout=20,
    )
    return paths, movie


def test_reopen_decode_every_frame_and_track_cell_flash(clips):
    paths, movie = clips
    report = qc.check(paths, movie, cuts=[4, 5, 6])
    assert "private-name" not in json.dumps(report, allow_nan=False)
    assert report["frames"] == 6
    assert report["max_mae"] < 6
    assert report["thumbnail"] == [160, 90]
    assert report["sha256"] == hashlib.sha256(movie.read_bytes()).hexdigest()
    for i, (path, row) in enumerate(zip(paths, report["samples"], strict=True)):
        assert row["source_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
        assert row["pts"] * Fraction(report["stream"]["time_base"]) == Fraction(i, 24)
    flags = report["warnings"]
    assert [(s["frame"], s["type"]) for s in flags] == [
        (2, "tile_pulse"),
        (4, "dark_fraction"),
        (5, "bright_fraction"),
        (6, "dark_fraction"),
    ]
    assert (flags[0]["column"], flags[0]["row"]) == (4, 2)
    assert any(s["type"] == "mean_step" for s in qc.check(paths, movie)["warnings"])
    for cuts in ([2, 4, 5, 6], [3, 4, 5, 6]):
        assert not any(
            s["type"] == "tile_pulse"
            for s in qc.check(paths, movie, cuts=cuts)["warnings"]
        )


def test_reject_wrong_edit_even_at_identical_duration(clips, tmp_path):
    paths, movie = clips
    with pytest.raises(ValueError, match="第 4 帧.*MAE"):
        qc.check([*paths[:3], paths[4], paths[3], paths[5]], movie, cuts=[4])
    with pytest.raises(ValueError, match="帧率"):
        qc.check(paths, movie, fps=25)
    with pytest.raises(ValueError, match="源画面"):
        qc.check(paths[:-1], movie)
    bad = tmp_path / "wrong-size.png"
    Image.new("RGB", (300, 180)).save(bad)
    with pytest.raises(ValueError, match="源图规格"):
        qc.check([bad, *paths[1:]], movie)


def test_reject_audio_preserving_video(clips, tmp_path):
    paths, movie = clips
    extra = tmp_path / "audio.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            movie,
            "-f",
            "lavfi",
            "-i",
            "anullsrc=d=0.25",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            extra,
        ],
        check=True,
        timeout=20,
    )
    with pytest.raises(ValueError, match="无声"):
        qc.check(paths, extra)


def test_malformed_frame_even_if_total_duration_and_average_rate_appear_right(
    monkeypatch,
):
    dimensions = {"width": 320, "height": 180, "pix_fmt": "yuv420p"}
    stream = dict(
        **dimensions,
        codec_type="video",
        codec_name="h264",
        avg_frame_rate="24/1",
        time_base="1/48",
        duration_ts=6,
    )
    rows = [dict(pts=pts, **dimensions) for pts in (0, 3, 4)]
    monkeypatch.setattr(
        qc, "_run", lambda args: json.dumps({"streams": [stream], "frames": rows})
    )
    with pytest.raises(ValueError, match="第 2 帧时间戳"):
        qc._probe("movie", 3, 24)
    rows[1].update(pts=2, width=640)
    with pytest.raises(ValueError, match="第 2 帧规格"):
        qc._probe("movie", 3, 24)
    stream["pix_fmt"] = "yuv444p"
    with pytest.raises(ValueError, match="yuv420p"):
        qc._probe("movie", 3, 24)


@pytest.mark.parametrize("cuts", [[0], [-1], [2], [True]])
def test_reject_invalid_cut_before_decoding(cuts):
    with pytest.raises(ValueError, match="切点"):
        qc.check(["one.png"], "absent.mp4", cuts=cuts)
