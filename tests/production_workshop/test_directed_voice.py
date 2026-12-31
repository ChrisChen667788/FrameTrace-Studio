"""Prevent ambiguous cuts, reused outputs or broken audio timestamps."""

import shutil
import subprocess

import pytest

from tools.align_workshop_voice import filters, mix, streams


@pytest.mark.parametrize(
    "bad",
    [
        [],
        [[0, 100]],
        [[0, 6000]],
        [[100, 500], [499, 1000]],
        [[0.0, 500]],
        [[True, 500]],
        [[6000, 7500]],
        [[0, 400, 500]],
    ],
)
def test_reject_invalid_spans(bad):
    with pytest.raises(ValueError):
        filters(bad, 7000)


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs FFmpeg"
)
def test_retime_copied_video(tmp_path):
    movie, voice, out = [
        tmp_path / name for name in ("demo.mp4", "stereo.wav", "with-audio.mp4")
    ]

    def generate(source, *args):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", source, *args],
            check=True,
        )

    generate("color=blue:s=64x64:r=24:d=10", "-c:v", "libx264", movie)
    generate(
        "anullsrc=channel_layout=stereo:sample_rate=48000:d=10",
        "-c:a",
        "pcm_s16le",
        voice,
    )
    with pytest.raises(ValueError):
        mix(movie, voice, [[0, 4000]], out)
    assert not out.exists()
    spans = [[100, 5200], [5300, 9300]]
    mix(movie, voice, spans, out)
    v, a = streams(out)
    assert int(v["nb_frames"]) == 240 and abs(float(a["duration"]) - 10) < 0.022

    def packets(path):
        return subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                path,
                "-map",
                "0:v:0",
                "-c:v",
                "copy",
                "-f",
                "hash",
                "-",
            ]
        )

    assert packets(movie) == packets(out)
    with pytest.raises(ValueError):
        mix(movie, voice, spans, out)
