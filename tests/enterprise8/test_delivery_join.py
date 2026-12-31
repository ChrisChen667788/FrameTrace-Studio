"""Guard the real frame-level path even when timing and codecs match."""

import shutil
import subprocess
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from frametrace.enterprise8 import split


@pytest.fixture(scope="module")
def videos(tmp_path_factory):
    root = tmp_path_factory.mktemp("join")
    streams = []
    for color in ["blue", "red", "green"]:
        path = root / (color + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=1280x720:r=24:d=0.25",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(path),
            ],
            check=True,
        )
        streams.append(path.read_bytes())
    return streams


class Client:
    def __init__(self, streams):
        self.clips = streams[:2]
        self.rows = [
            {
                "sid": f"S{i:02}",
                "job": f"course.S{i:02}",
                "batch": "course",
                "source": "a" * 64,
                "frames": 6,
                "state": "review",
                "sha": sha256(buf).hexdigest(),
                "certificate": f"N{i}",
            }
            for i, buf in enumerate(self.clips, 1)
        ]
        self.events = 0

    def call(self, path):
        if path == "/state":
            self.events += 1
            return {
                "project_sha": "a" * 64,
                "shot_count": 2,
                "segments": [dict(r) for r in self.rows],
            }
        return self.clips[int(path.split("/")[2][-1]) - 1]


def test_output_uses_decoded_frame_sequence(tmp_path, videos):
    c = Client(videos)
    out = tmp_path / "review.mp4"
    r = split.join(c, "course", out)
    assert (
        len(r["decoded_frames_sha256"]) == 64
        and r["frames"] == 12
        and not r["release_approved"]
    )
    assert sha256(out.read_bytes()).hexdigest() == r["sha"]
    with pytest.raises(FileExistsError):
        split.join(c, "course", out)
    assert c.events == 3 and list(tmp_path.iterdir()) == [out]


def test_bad_media_and_missing_tail(tmp_path, videos):
    c = Client(videos)
    c.clips[-1] = videos[-1]
    with pytest.raises(ValueError, match="摘要"):
        split.join(c, "course", tmp_path / "bad.mp4")
    c.rows.pop()
    with pytest.raises(ValueError):
        split.join(c, "course", tmp_path / "late.mp4")
    assert not list(tmp_path.iterdir())


def test_equal_length_wrong_frames(tmp_path, videos, monkeypatch):
    # A broken concat can still return two valid tracks, 12 frames and all correct PTS.
    original = subprocess.run

    def swapped(args, *a, **k):
        if "concat" in args:
            directory = Path(args[-1]).parent
            (directory / "clip1.mp4").write_bytes(videos[-1])
        return original(args, *a, **k)

    monkeypatch.setattr(subprocess, "run", swapped)
    with pytest.raises(ValueError, match="逐帧不符"):
        split.join(Client(videos), "course", tmp_path / "bad.mp4")
    assert not list(tmp_path.iterdir())


def test_racing_output_survives(tmp_path, videos, monkeypatch):
    c = Client(videos)
    out = tmp_path / "master.mp4"
    call = c.call

    def race(path):
        if path == "/state" and c.events == 1:
            out.write_bytes(b"previous")
        return call(path)

    monkeypatch.setattr(c, "call", race)
    with pytest.raises(FileExistsError):
        split.join(c, "course", out)
    assert out.read_bytes() == b"previous"


def test_low_space_preserves_draft(tmp_path, videos, monkeypatch):
    c = Client(videos)
    draft = tmp_path / "draft"
    draft.write_text("still editing")
    monkeypatch.setattr(shutil, "disk_usage", lambda _: SimpleNamespace(free=1))
    with pytest.raises(ValueError, match="空间"):
        split.join(c, "course", tmp_path / "bad.mp4")
    assert list(tmp_path.iterdir()) == [draft] and draft.read_text() == "still editing"
