"""Workshop tests: independent example oracles, parsable media, invalid inputs, and workflow joins."""

import base64
import csv
import io
import json
import math
import shutil
import struct
import subprocess
import xml.etree.ElementTree as ET
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.production_lab.core import checked_files, encode, validate
from frametrace.production_lab.post_audio import audio, wav_bytes
from frametrace.production_plus.studio_media import png, png_bytes
from frametrace.production_workshop.studio import features

TASKS = {t.step: t for t in features()}
assert list(TASKS) == list(range(451, 501))


def run(step, **fields):
    task = TASKS[step]
    d = task.example | fields
    old = deepcopy(d)
    validate(task, d)
    out = task.run(d)
    assert out.summary and out.files
    checked_files(out.files)
    encode(out.data)
    assert old == d
    return out


def data(step):
    return run(step).data


def binary(raw):
    return base64.b64encode(raw).decode()


def frames(out, name):
    return audio(binary(out.files[name + ".wav"]))


def image(step):
    return png(binary(next(iter(run(step).files.values()))))


def test_fcpx_roundtrip():
    r = run(451, title="A & <B>")
    root = ET.fromstring(r.files["assembly.fcpxml"])
    assert root.find(".//project").get("name") == "A & <B>"
    assert root.find(".//sequence").get("duration") == "120/24s"
    assert [v.get("start") for v in root.findall(".//asset-clip")] == [
        "12/24s",
        "24/24s",
    ]
    clips = TASKS[451].example["clips"]
    clips[1]["start"] += 4
    assert (
        ET.fromstring(run(451, clips=clips).files["assembly.fcpxml"])
        .find(".//gap")
        .get("duration")
        == "4/24s"
    )


def test_mlt_exclusive_to_inclusive():
    root = ET.fromstring(run(452).files["assembly.mlt"])
    assert [(c.get("in"), c.get("out")) for c in root.findall(".//entry")] == [
        ("12", "59"),
        ("24", "95"),
    ]
    assert root.find(".//profile").get("frame_rate_num") == "24"


def test_ripple_splits_across_and_keeps_locked():
    a, b = data(453)["lanes"]
    assert [(c["source"], c["duration"], c["start"]) for c in a["clips"]] == [
        (12, 12, 0),
        (36, 24, 12),
        (24, 72, 36),
    ]
    assert b == TASKS[453].example["lanes"][1]


def test_move_collision_and_atomic_change():
    assert data(454)["lanes"][0]["clips"][1]["start"] == 64
    with pytest.raises(ValueError):
        run(454, moves=[{"lane": "V1", "id": "Pump", "delta": 10}])
    clips = run(
        454, moves=[{"lane": "V1", "id": key, "delta": 10} for key in ("Pump", "Valve")]
    ).data["lanes"][0]["clips"]
    assert [v["start"] for v in clips] == [10, 58]


def test_hold_retains_neighbours():
    r = data(455)
    assert r["frames"] == 132
    assert r["segments"][1:3] == [["P1", 35, 12, 47, 0], ["P1", 47, 13, 47, 1]]


def test_reverse_blend_and_stop():
    r = data(456)
    assert r["directions"] == [-1, 0]
    assert r["samples"][1] == [1, 98, 0.5]
    assert r["samples"][4:] == [[f, 94, 0] for f in range(4, 7)]


def test_clap_intersection():
    assert data(457) == {
        "markers": [
            {"reel": "A", "source": 0, "duration": 120},
            {"reel": "B", "source": 25, "duration": 120},
        ],
        "clap": 20,
    }


def test_transition_offsets():
    r = run(458)
    assert r.data["frames"] == 150 and r.data["starts"] == [36, 102]
    assert b"offset=4.250" in r.files["xfade.txt"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="local FFmpeg unavailable")
def test_xfade_consumed_by_ffmpeg():
    r = run(458)
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-filter_complex_threads", "1"]
    for seconds, color in [(2, "red"), (3, "blue"), (2, "green")]:
        cmd += ["-f", "lavfi", "-i", f"color=c={color}:s=32x16:r=24:d={seconds}"]
    cmd += [
        "-filter_complex",
        r.files["xfade.txt"].decode(),
        "-map",
        "[v2]",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "yuv444p",
        "pipe:1",
    ]
    raw = subprocess.run(cmd, timeout=10, check=True, capture_output=True).stdout
    assert len(raw) == 32 * 16 * 3 * 150


def test_markers_and_formula_literal():
    assert data(459)["rows"] == [["Valve", 0, "V1", 24, "核对阀位"]]
    out = run(459, notes=[{"frame": 2, "text": "=x"}])
    assert b"'=x" in out.files["pull.csv"]


def test_trimmed_handles():
    r = data(460)
    assert r["short"] == ["Pump"]
    assert r["cuts"][0]["source"] == 0 and r["cuts"][0]["tail"] == 18


def test_hermite_endpoint_tangents():
    r = data(461)
    assert r["positions"][24] == [5, 0, 5] and r["length_m"] == pytest.approx(10)
    m = run(
        461,
        keys=[
            {"frame": 0, "p": [0, 0, 0], "v": [1, 0, 0]},
            {"frame": 24, "p": [1, 0, 0], "v": [1, 0, 0]},
        ],
    )
    assert [p[0] for p in m.data["positions"]] == pytest.approx(
        [i / 24 for i in range(25)]
    )


def test_slerp_antipodes():
    assert data(462)["rotations"][12] == pytest.approx([0, 2**-0.5, 0, 2**-0.5])
    assert run(462, b=[0, 0, 0, -1]).data["degrees"] == 0


def test_clipping_sides():
    assert data(463)["masks"] == [[], ["horizontal"]]
    assert run(463, points=[[1, 1, 1]], aspect=1, fov=90).data["outside"] == 0


def test_pupil_offset():
    assert data(464)["rows"][2] == pytest.approx([90, -100, 100])


def test_hyperfocal():
    assert data(465)["near"] == pytest.approx(4040)
    assert run(465, focus=20050).data["far"] is None


def test_log_zoom():
    assert data(466)["lens_mm"][24] == 50


def test_limited_follow():
    assert data(467)["lag_m"] == [0, 0, 0, 0.25]


def test_jerk_index():
    assert data(468) == {"events": [3], "peak": 3456}


def test_lens_map():
    assert data(469)["rows"] == [[0, 0, 0, 0], [1, 0, 1.1, 0]]


def test_animated_camera_accessor_layout():
    assert data(470) == {"keys": 4, "seconds": 0.125}
    route = data(461)
    payload = run(470, positions=route["positions"], fps=route["fps"])
    doc = json.loads(payload.files["rail.gltf"])
    assert doc["animations"][0]["channels"][0]["target"] == {
        "node": 0,
        "path": "translation",
    }
    raw = base64.b64decode(doc["buffers"][0]["uri"].split(",")[1], validate=True)
    assert len(raw) == 49 * 16
    assert struct.unpack_from("<f", raw, 48 * 4)[0] == 2
    assert struct.unpack_from("<3f", raw, 49 * 4 + 24 * 12) == (5, 0, 5)
    assert struct.unpack_from("<3f", raw, len(raw) - 12) == (10, 0, 5)


@pytest.mark.parametrize(
    "step,key,expected",
    [
        (471, "tail", 65),
        (472, "solids_pct", 30),
        (473, "flow_m3_h", 100),
        (474, "peak_kw", 10),
        (475, "force_kn", 12.5 * math.pi),
        (476, "duty_kw", 70),
        (477, "turn_deg", -180),
        (478, "end_m", 8),
        (479, "fraction", 0.85),
        (480, "tonnes_h", 216),
    ],
)
def test_svg_and_metrics(step, key, expected):
    result = run(step)
    assert result.data[key] == pytest.approx(expected)
    assert result.data["ms"] == 3000
    assert len(result.files) == 1
    body = next(iter(result.files.values()))
    root = ET.fromstring(body)
    assert root.get("viewBox") == "0 0 1280 720"
    animations = []
    for node in root.iter():
        assert node.tag.split("}")[-1] in {
            "svg",
            "rect",
            "line",
            "circle",
            "text",
            "g",
            "animate",
            "animateTransform",
            "path",
        }
        assert not any(k.endswith("href") or k.startswith("on") for k in node.attrib)
        if node.get("dur"):
            animations.append(node.get("dur"))
    assert animations and set(animations) == {"3000ms"}


def test_extreme_flow_and_conservation():
    assert run(471, product=0).data["tail"] == 100
    assert run(471, product=100).data["yield_pct"] == 100
    assert run(478, net=-10).data["end_m"] == 0
    result = run(476, efficiency=1).data
    assert result["hot_out"] == 20
    assert 2 * (90 - result["hot_out"]) == 4 * (result["cold_out"] - 20)


def test_ass_tracks():
    lines = run(481).files["bilingual.ass"].decode("utf-8-sig")
    assert lines.count("Dialogue:") == 2
    assert r"矿浆进入磨机\N" in lines and "0:00:00.08,0:00:01.33" in lines


def test_glossary():
    assert data(482)["missing"] == [[2, "泵速", "pump rpm"]]


def test_uncovered_ms():
    assert [r["uncovered_ms"] for r in data(483)["coverage"]] == [20, 1430]


def test_subtitle_retime():
    assert data(484)["cues"][0]["start"] == 177


def test_cut_subtitle_no_loss():
    assert [v["end"] for v in data(485)["cues"]] == [600, 900, 1330, 3430]


def test_punctuation():
    assert data(486)["issues"] == [[1, 3, "缺失右符号", "）"]]


def test_bilingual_numbers():
    assert data(487)["changes"] == [{"line": 1, "missing": ["12%"], "added": ["21%"]}]


def test_pronunciation_max_match():
    assert data(488)["hits"] == [[1, 80, 2, 4, "磨矿", "mó kuàng"]]


def test_overlap_frame():
    assert data(489)["rows"][0][1:3] == [1, 32]
    common = run(
        489,
        cues=[
            {"text": "甲", "start": 0, "end": 80},
            {"text": "乙", "start": 80, "end": 120},
        ],
    )
    assert common.data["rows"][1][3] == 1


def test_recordings_do_not_guess_missing_takes():
    assert data(490)["selected"] == [
        {"line": 1, "padding_ms": 50, "choices": ["C"]},
        {"line": 2, "padding_ms": None, "choices": []},
    ]


def test_sample_gain():
    wave = binary(wav_bytes(8000, 1, [-16000, -2000, 0, 2000, 16000]))
    assert data(491)["peak"] < data(491)["peak_in"]
    assert list(frames(run(491, wav=wave, ratio=2), "compressed")[2]) == [
        -8000,
        -2000,
        0,
        2000,
        8000,
    ]


def test_block_gate():
    assert data(492)["reduced_blocks"] == 2
    x = run(492, wav=binary(wav_bytes(8000, 1, [1, 1, 300, 300])), block=2, remain=0)
    assert list(frames(x, "quiet")[2]) == [0, 0, 300, 300]


def test_patch_matches_only_selection():
    wave = audio(TASKS[493].example["wav_a"])[2]
    patched = frames(run(493), "patch")[2]
    assert patched == wave[:320] + wave[:80] + wave[400:]


def test_split_stereo():
    r = run(494)
    wave = audio(TASKS[494].example["wav"])[2]
    assert frames(r, "left")[2] == wave[::2]
    assert frames(r, "right")[2] == wave[1::2]


def test_fade_leaves_middle_intact():
    x = audio(TASKS[495].example["wav"])[2]
    y = frames(run(495), "fade")[2]
    assert y[0] == y[-1] == 0 and y[64:-80] == x[64:-80]


def test_mask_edge():
    im = image(496)
    assert im.getpixel((99, 84)) == (15, 24, 38, 255)
    assert im.getpixel((100, 84)) == png(TASKS[496].example["png"]).getpixel((100, 84))


def test_alpha_composite_offsets():
    out = image(497)
    scene = TASKS[497].example
    assert out.getpixel((200, 50)) != png(scene["png_a"]).getpixel(
        (200, 50)
    ) or out.getpixel((220, 50)) != png(scene["png_a"]).getpixel((220, 50))
    assert out.getpixel((10, 10)) == png(scene["png_a"]).getpixel((10, 10))


def test_pad_and_narrow_image():
    assert data(498)["rect"] == [0, 10, 320, 160]
    assert image(498).getpixel((15, 5)) == (0, 0, 0, 255)
    tiny = binary(png_bytes(Image.new("RGB", (1, 50))))
    assert run(498, png=tiny, size=[1, 1]).data["rect"] == [0, 0, 1, 1]


def test_histogram_integral():
    raw = run(499).files["levels.csv"].decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(raw)))[1:]
    assert (
        len(rows) == 256
        and [sum(int(r[i]) for r in rows) for i in [1, 2, 3]] == [28800] * 3
    )


def test_split_view():
    a = png(TASKS[500].example["png_a"])
    b = png(TASKS[500].example["png_b"])
    im = image(500)
    assert im.crop((0, 0, 100, 120)).tobytes() == a.crop((0, 0, 100, 120)).tobytes()
    assert im.crop((100, 0, 240, 120)).tobytes() == b.crop((100, 0, 240, 120)).tobytes()


def rejections():
    bad_clips = TASKS[452].example["clips"]
    bad_clips[1]["start"] = 47
    locked = TASKS[453].example["lanes"]
    locked[0]["locked"] = True
    bad_ass = TASKS[481].example["cues"]
    bad_ass[0]["target"] = r"{\pos(0,0)}"
    cases = [
        {"fps": 29},
        {"clips": bad_clips},
        {"lanes": locked},
        {"moves": [{"lane": "V2", "id": "Valve", "delta": 1}]},
        {"frame": 120},
        {"keys": [{"time": 0, "frame": 1}, {"time": 0, "frame": 2}]},
        {
            "cameras": [
                {"reel": "A", "clap": 5, "length": 5},
                {"reel": "B", "clap": 1, "length": 8},
            ]
        },
        {"frames": [48, 15, 48]},
        {"notes": [{"frame": 40, "text": " "}]},
        {"pad": -1},
        {"keys": [{"frame": 1, "p": [1, 1, 1], "v": [1, 1, 1]}] * 2},
        {"a": [0] * 4},
        {"far": 0.05},
        {"degrees": [361]},
        {"focus": 49},
        {"start": 0},
        {"speed": 0},
        {"positions": [[1, 1, 1]] * 3},
        {"coeff": [0, 0, 1]},
        {"positions": [[0, 0, 0]]},
        {"product": 100.01},
        {"water": 0},
        {"lift": 60},
        {"a": [1, 2]},
        {"pressure": 0},
        {"inlet": [10, 20]},
        {"teeth": [22.5, 48]},
        {"net": 42},
        {"value": -1},
        {"speed": 0},
        {"cues": bad_ass},
        {"terms": TASKS[482].example["terms"] * 2},
        {"translation": TASKS[483].example["translation"] * 2},
        {"offset": -999},
        {"cuts": [500, 500]},
        {"cues": [{"start": 0, "end": 10, "text": " "}]},
        {"cues": [{"start": 0, "end": 30, "source": "A", "target": ""}]},
        {"terms": TASKS[488].example["terms"] * 2},
        {"fps": 0},
        {"takes": TASKS[490].example["takes"] * 2},
        {"ratio": 0.5},
        {"remain": 1.1},
        {"source": 760},
        {"wav": TASKS[491].example["wav"]},
        {"lead": 750},
        {"rects": [[2, 0, 239, 120]]},
        {"offset": [240, 0]},
        {"size": [4096, 681]},
        {"low": 240},
        {"split": 240},
    ]
    assert len(cases) == 50
    return list(enumerate(cases, 451))


@pytest.mark.parametrize("step,patch", rejections())
def test_invalid_input_is_rejected(step, patch):
    with pytest.raises(ValueError):
        run(step, **patch)
