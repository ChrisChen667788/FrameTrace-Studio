"""Synthetic, lossless MOVs for local picture review. No project files required."""

import json
import shutil
import subprocess
from fractions import Fraction

import pytest
from PIL import Image

from frametrace.media_next import local
from frametrace.media_next.__main__ import main
from frametrace.media_next.picture import Coverage, Track

MEDIA = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="需要本机 FFmpeg 和 ffprobe",
)
SIZE = (48, 24)


def encode(path, images, *filters):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-xerror",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            "48x24",
            "-r",
            "24",
            "-i",
            "pipe:0",
            *filters,
            "-fps_mode",
            "passthrough",
            "-c:v",
            "libx264rgb",
            "-crf",
            "0",
            path,
        ],
        input=b"".join(im.tobytes() for im in images),
        check=True,
        timeout=30,
    )
    return path


def plan(n, **extra):
    return {
        "video": {
            "width": 48,
            "height": 24,
            "codec": "h264",
            "fps": "24",
            "frames": n,
            "motion": True,
            **extra,
        },
        "tracks": [],
        "tail_ms": 0,
    }


def records(directory, kind="frames"):
    return [
        json.loads(line)
        for line in (directory / f"{kind}.jsonl").read_text().splitlines()
    ]


def solid(red):
    return Image.new("RGB", SIZE, (red, 70, 80))


@MEDIA
def test_68_noise_cut_slow_fade_and_last_frame(tmp_path):
    # Slow +1 fade, noisy hold, short candidates around a cut, a true hold to EOF.
    values = [
        *range(30, 41),
        80,
        79,
        81,
        78,
        82,
        100,
        101,
        101,
        102,
        210,
        209,
        212,
        208,
    ]
    src = encode(tmp_path / "plate.mov", map(solid, values))
    spec = plan(
        len(values),
        cuts=[0, 18],
        near_freeze={"min_frames": 4, "tolerance": 2},
        events=[
            {"id": "cut", "start": 16, "end": 20},
            {"id": "final", "start": 18, "end": 24},
        ],
    )
    out = tmp_path / "scan"
    result = local.inspect(src, spec, out)
    assert result["state"] == "blocked"
    v = result["video"]
    assert v["first"] == {"near_freeze": 12}
    assert result["pin_files"] == ["review-95-0001.json"]
    pins = local.read_json(out / result["pin_files"][0])
    assert pins["media_binding"] == {"sha256": local.sha(src), "frames": 24}
    assert [(r["frame"], r["step"]) for r in pins["annotations"]] == [
        (12, "F0"),
        (15, "F0"),
        (21, "F18"),
        (23, "F18"),
    ]
    assert all("近似冻结" in r["note"] for r in pins["annotations"])
    assert v["flagged_frames"] == 7 and v["coverage_complete"]
    assert [(s["decoded"], s["flagged_frames"]) for s in v["shots"]] == [
        (18, 4),
        (6, 3),
    ]
    assert [(e["decoded"], e["flagged_frames"]) for e in v["events"]] == [
        (4, 0),
        (6, 3),
    ]
    rows = records(out)
    assert rows[18]["shot_start"] == 18 and rows[18]["events"] == ["cut", "final"]
    assert rows[21]["anchor"] == 20
    assert [(r["start"], r["end"]) for r in records(out, "runs")] == [
        (12, 16),
        (21, 24),
    ]
    with Image.open(out / "near_freeze-12.png") as first:
        assert first.tobytes() == solid(79).tobytes()


def point(i, left):
    return {"frame": i, "box": [left, 4, left + 4, 8]}


@MEDIA
def test_68_following_track_cli_damage_and_rollback(tmp_path):
    imgs = [solid(20 + i * 8) for i in range(8)]
    positions = [2, 4, 6, 8, 28, 26, 24, 22]
    for i, (im, x) in enumerate(zip(imgs, positions, strict=True)):
        im.paste((128, 60, i), (x, 4, x + 4, 8))
    approved = encode(tmp_path / "approved.mov", imgs)
    clean = encode(tmp_path / "prior.mov", imgs)
    before = local.sha(clean)
    keys = [point(i, positions[i]) for i in (0, 3, 4, 7)]
    spec = plan(
        8,
        cuts=[0, 4],
        protect_track=keys,
        reference_sha256=local.sha(approved),
        tolerance=1,
    )
    local.save(tmp_path / "contract.json", spec)
    for i in (1, 3, 4, 7):
        imgs[i].putpixel((positions[i] + 3, 7), (130, 60, i))
    imgs[5].putpixel((26, 4), (129, 60, 5))  # exactly at tolerance
    imgs[6].putpixel((28, 4), (255, 255, 255))  # right edge is outside
    bad = encode(tmp_path / "bad.mov", imgs)
    scan = tmp_path / "scan"
    args = [
        "inspect",
        str(bad),
        str(tmp_path / "contract.json"),
        str(scan),
        "--reference",
        str(approved),
    ]
    assert main(args) == 2
    report = local.read_json(scan / "review.json")
    assert report["video"]["first"] == {"occlusion": 1}
    bound = local.read_json(scan / report["pin_files"][0])
    assert [a["frame"] for a in bound["annotations"]] == [1, 3, 4, 7]
    assert report["video"]["flagged_frames"] == 4
    assert [r["max_delta"] for r in records(scan)] == [0, 2, 0, 2, 2, 1, 0, 2]
    assert [r["protect_box"][0] for r in records(scan)] == positions
    assert [(r["start"], r["end"]) for r in records(scan, "runs")] == [
        (1, 2),
        (3, 4),
        (4, 5),
        (7, 8),
    ]
    with Image.open(scan / "occlusion-map.png") as heat:
        assert heat.size == SIZE
        assert heat.getpixel((7, 7)) == (2, 0, 0)
        assert heat.getpixel((28, 4)) == (0, 0, 0)
    evidence = local.sha(scan / "review.json")
    assert main(args) == 2
    old = local.inspect(clean, spec, tmp_path / "restored", approved)
    assert old["state"] == "review" and not old["independent_acceptance"]
    assert local.sha(clean) == before and local.sha(scan / "review.json") == evidence


@pytest.mark.parametrize(
    "keys",
    [
        [point(0, 1), point(5, 2)],  # missing cut
        [point(0, 1), point(2, 1), point(3, 2), point(3, 2), point(5, 2)],
        [point(0, 1), point(3, 1), point(2, 2), point(5, 2)],
        [point(0, 1), point(2, 1), point(3, 2), point(5, 46)],
    ],
)
def test_68_reject_uncovered_or_invalid_track(keys):
    with pytest.raises(ValueError):
        Track(keys, SIZE, {0, 3}, 6)


def test_68_interpolate_half_up_and_single_frame_shot():
    track = Track([point(0, 20), point(1, 7), point(3, 2)], SIZE, {0, 1}, 4)
    assert [track.at(i)[0] for i in range(4)] == [20, 7, 5, 2]


@MEDIA
def test_68_bad_reference_isolation(tmp_path):
    src = encode(tmp_path / "src.mov", map(solid, [25, 35, 45, 55]))
    short = encode(tmp_path / "short.mov", map(solid, [25, 35, 45]))
    alias = tmp_path / "same.mov"
    alias.hardlink_to(src)
    for ref, pin, reason in [
        (short, local.sha(src), "摘要"),
        (short, local.sha(short), "帧数"),
        (alias, local.sha(src), "自身"),
    ]:
        out = tmp_path / "failed"
        spec = plan(4, protect_track=[point(0, 1), point(3, 7)], reference_sha256=pin)
        with pytest.raises(ValueError, match=reason):
            local.inspect(src, spec, out, ref)
        assert not out.exists()


@MEDIA
def test_68_contract_count_unmapped_and_missing(tmp_path):
    src = encode(tmp_path / "src.mov", map(solid, [25, 35, 45, 55]))
    for n in [3, 5]:
        out = tmp_path / str(n)
        result = local.inspect(
            src, plan(n, events=[{"id": "tail", "start": n - 1, "end": n}]), out
        )
        assert result["state"] == "blocked" and "frames" in result["issues"]
        assert not result["video"]["coverage_complete"]
        assert result["video"]["events"][0]["decoded"] == int(n == 3)
    assert records(tmp_path / "3")[-1]["issues"] == ["unmapped"]


@MEDIA
def test_68_pts_gap_vs_average_rate(tmp_path):
    src = encode(
        tmp_path / "vfr.mov", map(solid, range(25, 45)), "-vf", r"setpts=PTS+gte(N\,9)"
    )
    out = tmp_path / "report"
    result = local.inspect(src, plan(20), out)
    assert result["state"] == "blocked" and not result["video"]["coverage_complete"]
    assert result["video"]["first_contract_drift"] == 9
    assert not result["pin_files"] and not list(out.glob("review-95-*.json"))
    assert records(out)[9]["ms"] == 416.667
    assert local.first_drift([0, 1, 3, 4], Fraction(1, 36), Fraction(24)) is None


@pytest.mark.parametrize(
    ("tags", "issue"),
    [
        ({"color_transfer": "smpte2084"}, "hdr"),
        ({"color_transfer": "arib-std-b67"}, "hdr"),
        ({"side_data_list": [{"side_data_type": "DOVI configuration record"}]}, "hdr"),
        ({"color_primaries": "bt2020"}, "wide_gamut"),
        ({"pix_fmt": "yuv420p10le"}, "unknown_color"),
        ({"pix_fmt": "yuv420p10le", "color_transfer": "bt709"}, None),
    ],
)
def test_68_unsupported_color(tags, issue):
    assert local.color_issue({"pix_fmt": "yuv420p", **tags}) == issue


@MEDIA
@pytest.mark.parametrize(
    ("fault", "message"),
    [
        ("truncated", "缺帧 F2"),
        ("extra", "多帧"),
        ("replaced", "检查期间参考文件发生变化"),
    ],
)
def test_68_interrupted_reference_leaves_no_partial_review(
    tmp_path, monkeypatch, fault, message
):
    src = encode(tmp_path / "master.mov", map(solid, [25, 35, 45, 55]))
    pin = local.sha(src)
    approved = tmp_path / "reference.mov"
    shutil.copyfile(src, approved)
    out = tmp_path / "check"
    spec = plan(4, protect_track=[point(0, 1), point(3, 3)], reference_sha256=pin)
    decoder = local.decode

    def inject(path, video):
        for i, raw in enumerate(decoder(path, video)):
            if path == approved and i == 2:
                if fault == "truncated":
                    return
                if fault == "extra":
                    yield raw
            yield raw
        if path == approved and fault == "replaced":
            approved.write_bytes(b"replaced test copy")

    monkeypatch.setattr(local, "decode", inject)
    with pytest.raises(ValueError, match=message):
        local.inspect(src, spec, out, approved)
    assert not out.exists() and local.sha(src) == pin


@MEDIA
def test_68_low_noise_exact_black_and_short_tail(tmp_path):
    # A short candidate at EOF must still be written, without claiming a full run.
    images = [
        solid(40),
        solid(41),
        solid(41),
        solid(39),
        Image.new("RGB", SIZE),
        solid(75),
        solid(76),
    ]
    src = encode(tmp_path / "source.mov", images)
    out = tmp_path / "result"
    report = local.inspect(
        src, plan(len(images), near_freeze={"min_frames": 4, "tolerance": 2}), out
    )
    assert report["video"]["decoded"] == len(images)
    assert [r["issues"] for r in records(out)] == [
        [],
        ["near_freeze"],
        ["freeze"],
        ["near_freeze"],
        ["black"],
        [],
        [],
    ]


def test_68_refuse_duplicate_windows_and_unbounded_output():
    event = {"id": "A", "start": 0, "end": 10}
    with pytest.raises(ValueError, match="事件代号重复"):
        Coverage({"events": [event, event]}, 10, None, None)
    with pytest.raises(ValueError, match="切点重复"):
        Coverage({"cuts": [0, 2, 2]}, 10, None, None)
    long = [{"id": f"overlap-{i}", "start": 0, "end": 864000} for i in range(100)]
    with pytest.raises(ValueError, match="逐帧事件展开过大"):
        Coverage({"events": long}, 864000, None, None)


@pytest.mark.parametrize(
    "info,reason",
    [
        ({"color_primaries": "smpte431", "color_transfer": "bt709"}, "wide_gamut"),
        ({"color_primaries": "smpte432", "color_transfer": "bt709"}, "wide_gamut"),
        ({"pix_fmt": "yuv420p9le"}, "unknown_color"),
        ({"pix_fmt": "gbrpf32le", "bits_per_raw_sample": "32"}, "unknown_color"),
        ({"pix_fmt": "yuv420p10le", "color_transfer": "bt709"}, None),
        ({"bits_per_raw_sample": "N/A"}, None),
    ],
)
def test_colour_contract(info, reason):
    assert local.color_issue({"pix_fmt": "yuv420p", **info}) == reason


@pytest.mark.parametrize("rate", [29.97, 59.94, "24000/1001"])
def test_paginated_pins_roundtrip_decimal_clock(tmp_path, rate):
    from frametrace.desk_next import frames
    from frametrace.media_next.pin_export import export_pins

    report = {
        "video": {
            "coverage_complete": True,
            "flagged_frames": 258,
            "shots": [{"start": 0, "end": 400}],
        },
        "contract": {"video": {"fps": rate, "frames": 400}},
        "source_sha256": "a" * 64,
    }
    (tmp_path / "runs.jsonl").write_text(
        "".join(
            json.dumps({"issue": "black", "start": i, "end": i + 2, "shot_start": 0})
            + "\n"
            for i in range(0, 387, 3)
        )
    )
    pages = export_pins(tmp_path, report)
    assert len(pages) == 2
    marks = []
    for name in pages:
        page = json.loads((tmp_path / name).read_text())
        assert Fraction(page["fps_num"], page["fps_den"]) == Fraction(str(rate))
        marks.extend(m["frame"] for m in frames(page)["markers"])
    assert marks == [i for i in range(387) if i % 3 < 2]


@MEDIA
@pytest.mark.parametrize("primaries", ["smpte431", "smpte432"])
def test_tagged_p3_stream_cannot_pass_as_sdr_or_offer_markers(tmp_path, primaries):
    src = tmp_path / "p3.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=black:s=48x24:r=24",
            "-frames:v",
            "6",
            "-c:v",
            "libx264",
            "-x264-params",
            f"colorprim={primaries}:transfer=bt709:colormatrix=bt709",
            str(src),
        ],
        check=True,
        timeout=30,
    )
    assert local.streams(src)[0]["color_primaries"] == primaries
    report = local.inspect(src, plan(6), tmp_path / "check")
    assert "wide_gamut" in report["video"]["issues"]
    assert report["video"]["flagged_frames"] == 6
    assert not report["video"]["coverage_complete"] and not report["pin_files"]
