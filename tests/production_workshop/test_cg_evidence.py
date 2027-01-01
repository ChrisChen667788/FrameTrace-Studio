"""Synthetic image-space motion probes, with no claim of physical calibration."""

import json
import math

import pytest
from PIL import Image

from frametrace import cg_evidence as e
from frametrace import cg_field_motion as m
from frametrace.cg_field import digest
from tools.cg_evidence import run
from tools.cg_field import SCHEMA, encode


def make_clip(signs=(1, -1)):
    n = 72
    args = {
        "box": [200, 95, 280, 175],
        "dark_below": 60,
        "offsets": [[-110, 0], [110, 0]],
        "source": "test",
    }
    pts = list(range(n))
    t = m.timings(pts, "1/30")
    d = {
        **args,
        "sha256": "a" * 64,
        "pts": pts,
        "time_base": "1/30",
        "times_s": t,
        "kind": "video_clip",
        "centers": [],
        "signals": [[], []],
    }
    raw = bytearray()
    for s in t:
        im = Image.new("RGB", (480, 270), "white")
        im.paste("black", (220, 115, 261, 156))
        for dx, sign in zip((-110, 110), signs, strict=True):
            pixels = bytes(
                round(130 + 110 * math.cos(math.tau * (4 * s - sign * y / 64)))
                for y in range(270)
            )
            red = Image.frombytes("L", (1, 270), pixels).resize((28, 270))
            plane = Image.new("L", red.size, 100)
            im.paste(Image.merge("RGB", (red, plane, plane)), (240 + dx - 14, 0))
        c = m._centroid(im, args["box"], 60)
        d["centers"].append(list(c))
        for o, signal in zip(d["offsets"], d["signals"], strict=True):
            signal.append(m._red(im, c, o))
        raw.extend(im.tobytes())
    return bytes(raw), m.cadence(d), args


@pytest.fixture(scope="module")
def clip():
    return make_clip()


@pytest.mark.parametrize("sign", [1, -1])
def test_known_speed_and_reverse(sign):
    t = [i / 30 for i in range(72)]
    strip = [
        [30 * math.cos(math.tau * (4 * s - sign * y / 64)) for y in range(129)]
        for s in t
    ]
    band = e.lane(strip, t, 4)
    assert band["phase"]["px_s"] == pytest.approx(sign * 256, abs=0.1)
    for lag in band["correlations"]:
        assert lag["valid_pairs"] == len(t) - lag["step"]
        assert lag["median_px_s"] == pytest.approx(sign * 256, abs=0.1)


def test_still_or_ambiguous():
    t = [i / 30 for i in range(72)]
    for v in ([30] * 129, [i % 8 for i in range(129)]):
        with pytest.raises(ValueError, match="位移证据不足"):
            e.correlation([v] * 72, t, 1)


def test_same_direction_rejected():
    raw, prior, _ = make_clip((1, 1))
    with pytest.raises(ValueError, match="双侧同向"):
        e.measure(raw, prior)


def test_wrong_length_timing_and_centroid(clip):
    raw, prior, _ = clip
    with pytest.raises(ValueError, match="帧数"):
        e.measure(raw[:-1], prior)
    for key, v in [("times_s", [0]), ("centers", [[235, 134]] * 72)]:
        with pytest.raises(ValueError):
            e.measure(raw, prior | {"tracking": prior["tracking"] | {key: v}})


def test_replay_including_pixels_outside_roi(tmp_path, clip):
    raw, prior, args = clip
    rgb = tmp_path / "input.rgb"
    report = tmp_path / "report.json"
    manifest = tmp_path / "case.json"
    out = tmp_path / "motion"
    rgb.write_bytes(raw)
    src = {"id": "test", "sha256": "a" * 64, "kind": "video_clip"}
    meta = {"schema": SCHEMA, "case": "fixture"}
    node = {"op": "cadence", "args": args}
    manifest.write_bytes(
        encode(
            meta
            | {
                "sources": [src | {"file": "offline.mp4"}],
                "checks": [node | {"id": "take"}],
            }
        )
    )
    report.write_bytes(
        encode(
            meta
            | {
                "manifest_sha256": digest(manifest),
                "sources": [src],
                "checks": {"take": node | {"result": prior}},
                "pending": ["witnessed_speed"],
            }
        )
    )
    params = (manifest, report, rgb, out, "take")
    sha = run(*params)
    obs = json.loads((out / "motion.json").read_bytes())
    assert obs["motion"] == "left_down_right_up"
    assert obs["rpm"] is None and not obs["simulation_updates"]
    assert not obs["original_reverified"] and not obs["independent_acceptance"]
    assert sha == run(*params, verify=True)
    with pytest.raises(ValueError):
        run(*params)
    rgb.write_bytes(b"\0" + raw[1:])
    with pytest.raises(ValueError, match="复验不符"):
        run(*params, verify=True)
    manifest.write_bytes(manifest.read_bytes() + b" ")
    with pytest.raises(ValueError, match="清单绑定失败"):
        run(*params, verify=True)


def test_remounted_proxy_validates_full_decode(tmp_path, clip):
    import shutil
    import subprocess

    if not all(shutil.which(x) for x in ("ffmpeg", "ffprobe")):
        pytest.skip("requires ffmpeg + ffprobe")
    from frametrace.cg_field import Source
    from tools.cg_evidence import verify_decode

    raw, _, _ = clip
    path = tmp_path / "proxy.mov"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            "480x270",
            "-framerate",
            "30",
            "-i",
            "-",
            "-c:v",
            "png",
            "-threads",
            "1",
            str(path),
        ],
        input=raw,
        check=True,
        timeout=30,
    )
    info = m.probe(Source("synthetic", "video_clip", path, digest(path)))
    verify_decode(path, info, raw)
    with pytest.raises(ValueError, match="完整解码"):
        verify_decode(path, info, b"\x00" + raw[1:])
    with pytest.raises(ValueError, match="时基"):
        verify_decode(path, info | {"time_base": "1/1"}, raw)
    with pytest.raises(ValueError, match="摘要"):
        verify_decode(path, info | {"sha256": "0" * 64}, raw)
