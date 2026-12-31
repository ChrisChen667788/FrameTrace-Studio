"""Tiny offline video fixtures for the per-shot assembly command."""

import hashlib
import json
import shutil
import subprocess
from array import array
from pathlib import Path

import pytest

from tools.assemble_routed_film import assemble


def run(*args):
    return subprocess.check_output(["ffmpeg", "-nostdin", "-v", "error", *args])


@pytest.fixture
def sample(tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("requires ffmpeg and ffprobe")
    clips = tmp_path / "素材"
    clips.mkdir()
    shots = []
    for i, color in enumerate(("red", "green", "blue")):
        file = clips / f"S{i}.mp4"
        voice = (
            [
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=250:sample_rate=48000:duration=0.25",
                "-c:a",
                "aac",
            ]
            if i == 1
            else []
        )
        run(
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s=1280x720:r=24:d=0.25",
            *voice,
            "-c:v",
            "libx264",
            "-threads",
            "1",
            file,
        )
        shots.append(
            {
                "id": f"S{i}",
                "media": str(file.relative_to(tmp_path)),
                "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
                "frames": 6,
                "audio": "source" if voice else "silent",
            }
        )
    cuts = tmp_path / "cuts.json"
    cuts.write_text(
        json.dumps({"schema": "frametrace.cuts.v1", "fps": 24, "shots": shots})
    )
    return cuts, tmp_path / "result.mp4"


def test_copy_and_mixed_audio(sample):
    cuts, out = sample
    result = assemble(cuts, out)
    assert (
        result["frames"] == 18
        and result["samples"] == 36000
        and result["video"] == "copy"
    )
    assert (
        result["source_shots"] == 1
        and result["sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    )
    pcm = array(
        "h", run("-i", out, "-map", "0:a:0", "-ac", "1", "-f", "s16le", "pipe:1")
    )
    assert (
        max(pcm[1000:10000]) < 10
        and max(pcm[14500:21500]) > 1000
        and max(pcm[27000:34500]) < 10
    )
    rgb = run(
        "-i",
        out,
        "-map",
        "0:v:0",
        "-vf",
        "scale=1:1",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "pipe:1",
    )
    for i in range(18):
        p = rgb[i * 3 : i * 3 + 3]
        assert p.index(max(p)) == i // 6
    with pytest.raises(ValueError, match="不存在"):
        assemble(cuts, out)


def test_verify_before_assembly(sample):
    cuts, out = sample
    obj = json.loads(cuts.read_text())
    first = obj["shots"][0].copy()
    for change, reason in [
        ({"sha256": "0" * 64}, "SHA-256"),
        ({"frames": 7}, "帧"),
        ({"audio": "source"}, "音轨"),
    ]:
        obj["shots"][0] = first | change
        cuts.write_text(json.dumps(obj))
        with pytest.raises(ValueError, match=reason):
            assemble(cuts, out)
        assert not out.exists()


@pytest.mark.parametrize(
    "path",
    [
        "../file.mp4",
        "/tmp/x.mp4",
        "https://example.invalid/x.mp4",
        "a/../b.mp4",
        r"..\x.mp4",
        "link.mp4",
        "sub/file.mp4",
        "normal.mp4",
    ],
)
def test_paths(tmp_path: Path, path):
    actual = tmp_path / "file.mp4"
    actual.write_bytes(b"opaque")
    (tmp_path / "link.mp4").symlink_to(actual)
    (tmp_path / "sub").symlink_to(tmp_path, target_is_directory=True)
    (tmp_path / "normal.mp4").hardlink_to(actual)
    cuts = tmp_path / "cuts.json"
    cuts.write_text(
        json.dumps(
            {
                "schema": "frametrace.cuts.v1",
                "fps": 24,
                "shots": [
                    {
                        "id": "S01",
                        "media": path,
                        "sha256": "0" * 64,
                        "frames": 96,
                        "audio": "silent",
                    }
                ],
            }
        )
    )
    with pytest.raises(ValueError, match="相对|链接"):
        assemble(cuts, tmp_path / "out.mp4")


def test_odd_frames_and_encoder_fallback(sample):
    # A different B-frame pattern forces the encoding path. Limit the
    # 1/24 encoder time base to video; AAC requires its own 1/48000 grid.
    cuts, out = sample
    obj = json.loads(cuts.read_text())
    file = cuts.parent / "alt.mp4"
    run(
        "-f",
        "lavfi",
        "-i",
        "color=white:s=1280x720:r=24",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-frames:v",
        "7",
        file,
    )
    obj["shots"] = [
        obj["shots"][0],
        {
            "id": "alt",
            "media": file.name,
            "frames": 7,
            "audio": "silent",
            "sha256": hashlib.sha256(file.read_bytes()).hexdigest(),
        },
    ]
    cuts.write_text(json.dumps(obj))
    result = assemble(cuts, out)
    assert result["video"] == "libx264"
    assert result["frames"] == 13 and result["samples"] == 26000
    assert result["source_shots"] == 0
    assert not any(run("-i", out, "-map", "0:a:0", "-f", "s16le", "pipe:1"))


def test_change_of_color_metadata_does_not_reset_video_clock(sample):
    cuts, out = sample
    data = json.loads(cuts.read_text())
    # Inserting BT.709 between untagged clips reinitializes FFmpeg's filter
    # graph. Counting frames with setpts=N would restart at zero each time.
    middle = data["shots"][1]
    file = cuts.parent / "tagged.mp4"
    run(
        "-i",
        cuts.parent / middle["media"],
        "-c:v",
        "libx264",
        "-colorspace",
        "bt709",
        "-color_range",
        "tv",
        "-c:a",
        "copy",
        file,
    )
    middle.update(media=file.name, sha256=hashlib.sha256(file.read_bytes()).hexdigest())
    cuts.write_text(json.dumps(data))
    result = assemble(cuts, out)
    assert result["frames"] == 18 and result["video"] == "libx264"
    assert (
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v",
                "-show_entries",
                "stream=color_space",
                "-of",
                "csv=p=0",
                out,
            ]
        ).strip()
        == b"bt709"
    )


def test_missing_tail_cannot_pass_as_silence(sample):
    cuts, out = sample
    data = json.loads(cuts.read_text())
    shot = data["shots"][1]
    short = cuts.parent / "missing.mp4"
    run(
        "-i",
        cuts.parent / shot["media"],
        "-c:v",
        "copy",
        "-af",
        "atrim=end_sample=2400",
        "-c:a",
        "aac",
        short,
    )
    shot.update(media=short.name, sha256=hashlib.sha256(short.read_bytes()).hexdigest())
    cuts.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="源音轨"):
        assemble(cuts, out)
    assert not out.exists()


def test_untagged_source_after_bt709_keeps_its_colour(sample):
    cuts, out = sample
    obj = json.loads(cuts.read_text())
    first = cuts.parent / "bt709.mp4"
    second = cuts.parent / "untagged.mp4"
    for path, extra in [(first, ["-colorspace", "bt709"]), (second, [])]:
        run(
            "-f",
            "lavfi",
            "-i",
            "color=0xd6fa8c:s=1280x720:r=24:d=0.25",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            *extra,
            path,
        )
    obj["shots"] = [
        {
            **obj["shots"][0],
            "media": p.name,
            "id": p.stem,
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }
        for p in (first, second)
    ]
    cuts.write_text(json.dumps(obj))
    assemble(cuts, out)

    def pixel(file, t):
        return run(
            "-ss",
            t,
            "-i",
            file,
            "-frames:v",
            "1",
            "-vf",
            "crop=2:2:100:100,format=rgb24",
            "-f",
            "rawvideo",
            "-",
        )[:3]

    a = pixel(second, "0.0")
    b = pixel(out, "0.3")
    assert (
        len(a) == len(b) == 3
        and max(abs(x - y) for x, y in zip(a, b, strict=True)) <= 4
    )
