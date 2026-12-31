"""Independent checks of 50 editing, diagram, language and media tools."""

import base64
import csv
import io
import json
import math
import shutil
import struct
import subprocess
import wave
from xml.etree import ElementTree as ET

import pytest
from PIL import Image

from frametrace.production_lab.core import checked_files, encode, validate
from frametrace.production_lab.post_audio import wav_bytes
from frametrace.production_lab.post_cut import CLIPS
from frametrace.production_plus.studio import features
from frametrace.production_plus.studio_media import png_bytes, swatch

TASKS = {t.step: t for t in features()}


def run(step, **kw):
    task = TASKS[step]
    params = task.example | kw
    validate(task, params)
    before = encode(params)
    result = task.run(params)
    assert encode(params) == before
    assert checked_files(result.files)
    return result


def raw(step, **kw):
    return next(iter(run(step, **kw).files.values()))


def mono(*values):
    return base64.b64encode(wav_bytes(8000, 1, values)).decode()


def pixels(content):
    with Image.open(io.BytesIO(content)) as im:
        return im.copy()


def data(step, **kw):
    return run(step, **kw).data


def pcm(content):
    with wave.open(io.BytesIO(content)) as audio:
        frames = audio.getnframes()
        return [r[0] for r in struct.iter_unpack("<h", audio.readframes(frames))]


@pytest.mark.parametrize("step", range(301, 351))
def test_deterministic_exports(step):
    result = run(step)
    assert result == run(step)
    assert json.loads(encode(result.data)) == result.data
    for filename, blob in result.files.items():
        if filename.endswith(".svg"):
            root = ET.fromstring(blob)
            assert root.get("viewBox") == "0 0 1280 720"
            assert any("animate" in t.tag for t in root.iter())
            assert all(
                "href" not in t.attrib and "script" not in t.tag for t in root.iter()
            )
        if filename.endswith(".csv"):
            rows = list(csv.reader(io.StringIO(blob.decode("utf-8-sig"))))
            assert rows and all(len(r) == len(rows[0]) for r in rows)
        if filename.endswith(".wav"):
            assert len(pcm(blob)) == result.data["frames"] * result.data["channels"]
        if filename.endswith(".png"):
            assert pixels(blob).size == (240, 120)
        if filename.endswith(".json"):
            assert json.loads(blob) == result.data


BAD = {
    301: {"clips": [CLIPS[0], dict(CLIPS[1], start=49)]},
    302: {"end": 48},
    303: {"marks": ["00:01:00;01"]},
    304: {"delta": 25},
    305: {"patch": CLIPS[0]},
    306: {"patch": dict(CLIPS[0], id="Extra", start=110)},
    307: {"marks": [{"frame": 120, "note": "x"}]},
    308: {"clips": [CLIPS[0], dict(CLIPS[1], reel="P1")]},
    309: {"new": [CLIPS[0], dict(CLIPS[1], start=13)]},
    310: {"denominator": 0},
    311: {"subject": [1200, 0]},
    312: {"depths": [0]},
    313: {"first": [1000, 540]},
    314: {"aspect": [1, 5000]},
    315: {"axis": [[0, 0], [0, 0]]},
    316: {"angle": 361},
    317: {"reference": -1},
    318: {"plane": [1, 0, 0, 1000]},
    319: {"points": [[1, 2, 3]] * 3},
    320: {"speed": 0},
    321: {"route": [[100, 200]] * 2},
    322: {"rod": 60},
    323: {"gap": 0},
    324: {"matrix": [[1], [2, 3]]},
    325: {"size": [1000, 1]},
    326: {"weights": [0] * 5},
    327: {"states": [{"name": "未知", "ms": 1000}]},
    328: {"xy": [[1, 2]] * 3},
    329: {"nodes": [{"name": "a", "parent": -1}, {"name": "b", "parent": 1}]},
    330: {"tol": 0},
    331: {"cues": [{"start": 1, "end": 20, "text": "a"}] * 2},
    332: {"target": "zh-cn"},
    333: {"pairs": [{"original": "a", "translated": ""}]},
    334: {"reel": "K"},
    335: {"pairs": [{"original": "{a", "translated": "b"}]},
    336: {"pairs": [{"original": "a"}]},
    337: {"lines": ["abcdefghijklmnopqrst"]},
    338: {"speaker": "丙"},
    339: {"end": 1000},
    340: {"lines": [{"text": "a", "pause": -1}]},
    341: {"hz": 4000},
    342: {"q": 0},
    343: {"start": 0},
    344: {"wav": mono(0, 5, 1)},
    345: {"wav": mono(0, 0, 0)},
    346: {"frequencies": [100, 100]},
    347: {"inside": 65},
    348: {"png_b": base64.b64encode(png_bytes(Image.new("RGB", (5, 4)))).decode()},
    349: {"png": swatch()},
    350: {"percent": -10},
}


@pytest.mark.parametrize("step", range(301, 351))
def test_invalid_inputs(step):
    with pytest.raises(ValueError):
        run(step, **BAD[step])


def test_edit_interchange():
    assert raw(301).decode().splitlines()[5:] == [
        "file 'V1.mov'",
        "inpoint 1.000000000",
        "outpoint 4.000000000",
        "duration 3.000000000",
    ]
    assert b"START=0\nEND=48" in raw(302)
    assert b"title=a\\=b\\#c\\;" in raw(302, chapters=[{"start": 1, "title": "a=b#c;"}])
    assert [x["frame"] for x in data(303)["marks"]] == [1799, 1800, 17982]
    assert data(303, nominal=60, marks=["00:01:00;04"])["marks"][0]["frame"] == 3600
    with pytest.raises(ValueError):
        run(301, clips=[dict(CLIPS[0], reel="path.mov")])


def test_three_edit_modes():
    a, b, c = data(304)["clips"]
    assert [a["duration"], b["source"], b["start"], c["source"], c["duration"]] == [
        54,
        24,
        54,
        66,
        18,
    ]
    inserted = data(305)
    assert inserted["frames"] == 140
    assert [(r["start"], r["source"]) for r in inserted["clips"]] == [
        (0, 12),
        (36, 8),
        (56, 48),
        (68, 24),
    ]
    replaced = data(306)
    assert replaced["frames"] == 120
    assert replaced["clips"][-1] == dict(CLIPS[1], start=56, source=32, duration=64)
    assert data(309, new=replaced["clips"])["changed"] == 20


def test_reel_identity():
    repeated = [CLIPS[0], dict(CLIPS[0], id="Copy", start=48)]
    marked = data(307, new=repeated)
    assert marked["missing"] == marked["ambiguous"] == 1
    assert marked["marks"][0]["new"] == [20, 68]
    assert data(308)["saved"] == 12
    assert data(308, clips=repeated)["ranges"][0]["ids"] == ["Pump", "Copy"]
    assert (
        data(309, new=[dict(c, id=str(i)) for i, c in enumerate(CLIPS)])["changed"] == 0
    )
    assert data(310) == {
        "start": 0,
        "end": 48048,
        "sizes": [1601, 1602],
        "samples": 48048,
    }
    assert data(310, start=777, count=100)["end"] == data(310, start=877)["start"]


def test_lens_and_axis():
    assert data(311)["rows"][0]["distance_mm"] == 1125
    assert [r["px"] for r in data(312)["rows"]] == pytest.approx([100 / 3, 0, -50 / 3])
    assert data(313)["rows"][0]["focal_mm"] == 18.75
    assert (
        data(314)["filter"] == "scale=3840:1080,setsar=1,crop=2592:1080:624:0:exact=1"
    )
    assert [r["crossed"] for r in data(315)["rows"]] == [False, False, True]
    assert data(316)["rows"][-1]["trail_px"] == 5
    assert data(317)["rows"][0]["right_pad"] == 100
    assert data(318)["rows"][-1] == {
        "u": 1440,
        "v": 300,
        "x": 1000,
        "y": 500,
        "z": -2000,
    }


def test_travel_and_lookahead():
    poses = data(319)["rows"]
    assert poses[0]["mm_s"] == 150
    assert poses[-1]["z"] == 300 and poses[-1]["mm_s"] == 450
    rows = data(320)["rows"]
    assert [r["left"] for r in rows] == [320, 360, 400, 440]
    for r, box in zip(rows, TASKS[320].example["boxes"]):
        assert r["left"] + 20 <= box["left"] and box["right"] <= r["right"] - 20


def test_geometry_data_graphics():
    assert data(321)["arrival_ms"] == pytest.approx(
        [0, 375 * 3000 / 1285, 685 * 3000 / 1285, 3000]
    )
    stroke = data(322)["displacement_mm"]
    assert (stroke[0], stroke[60], stroke[-1]) == (120, 0, 120)
    assert stroke[30] == pytest.approx(math.sqrt(240**2 - 60**2) - 180)
    assert data(323)["offsets_mm"] == [-25, 0, 25]
    stack = [{"name": str(i), "thickness": 10 + i} for i in range(4)]
    assert data(323, parts=stack, gap=3.5)["offsets_mm"] == [-5.25, -1.75, 1.75, 5.25]
    assert data(324)["hotspots"] == [[1, 2]]
    assert data(325)["area_mm2"] == 340000
    assert data(326)["peak_deg"] == [90]
    assert data(327)["totals_ms"] == {"告警": 800, "运行": 2100, "停机": 1100}
    assert data(328)["peak_um"] == 26
    assert data(329)["levels"] == 3 and len(data(329)["layout"]) == 5
    assert data(330)["outliers"] == [3]
    assert b"&lt;a&gt;" in raw(324, unit="<a>")


def test_xml_and_subtitle_conform():
    line = "<mark/> & 原文"
    cue = {"start": 20, "end": 40, "text": line}
    assert ET.fromstring(raw(331, cues=[cue])).find(".//{*}p").text == line
    unit = ET.fromstring(raw(332)).find(".//{*}trans-unit")
    assert unit.find("{*}source").text == "先看进料口。"
    assert "1300" in unit.find("{*}note").text
    assert len(ET.fromstring(raw(333)).findall(".//tu")) == 2
    assert [(r["start"], r["end"]) for r in data(334)["cues"]] == [
        (0, 800),
        (1000, 2000),
    ]
    assert data(335)["mismatches"][0]["translated"] == ["{v}"]
    assert (
        data(335, pairs=[{"original": "{x} {y}", "translated": "{y} {x}"}])[
            "mismatches"
        ]
        == []
    )
    assert data(336)["variants"][0][-1] == "1 3"
    assert data(337)["rows"][0]["lines"] == ["检查入口压力，", "再确认出口流量。"]
    assert data(338)["takes"][0][3] == "先看进料口。"
    assert data(339)["slots"] == [{"start": 1350, "end": 3250, "slack": 400}]
    ssml = ET.fromstring(raw(340, lines=[{"text": line, "pause": 180}]))
    assert len(ssml) == 2 and ssml[0].tail == line and ssml[1].attrib["time"] == "180ms"


def test_filters_and_pcm():
    def spectrum(blob):
        return [
            r["peak"] for r in data(346, wav=base64.b64encode(blob).decode())["rows"]
        ]

    hp = spectrum(raw(341))
    notch = spectrum(raw(342))
    assert hp[0] < 200 and hp[2] > 4500
    assert notch[2] < 200 and notch[0] > 950
    assert pcm(raw(343, wav=mono(1, 6, 32000, -32000, 15, 7), start=2, end=4)) == [
        1,
        6,
        9,
        12,
        15,
        7,
    ]
    pair = base64.b64encode(wav_bytes(8000, 2, [100, 20, 0, -20])).decode()
    assert pcm(raw(344, wav=pair)) == [80, 40, -5, -15]
    assert data(345)["ranges"] == [{"start": 310, "end": 430, "length_ms": 15}]
    pure = mono(*(round(3000 * math.sin(math.tau * i / 16)) for i in range(800)))
    level = data(346, wav=pure, frequencies=[500])["rows"][0]
    assert level["peak"] == pytest.approx(3000, abs=1)


def test_png_outputs_and_bounds():
    img = pixels(raw(347))
    assert img.getpixel((0, 0))[-1] == 0 and img.getpixel((20, 50)) == (
        10,
        58,
        135,
        255,
    )
    assert data(348)["bounds"] == [15, 30, 139, 90]
    assert data(348, png_b=swatch())["count"] == 0
    proof = run(349)
    assert pixels(proof.files["alpha.png"]).getpixel((180, 60)) == 165
    assert pixels(proof.files["proof.png"]).mode == "RGB"
    assert data(350)["outside"] == 540
    for blob in [
        b"x" * 70,
        base64.b64decode(swatch())[:-5],
        png_bytes(Image.new("RGB", (4097, 1))),
    ]:
        with pytest.raises(ValueError):
            run(347, png=base64.b64encode(blob).decode())


@pytest.mark.skipif(
    not shutil.which("ffprobe") or not shutil.which("ffmpeg"),
    reason="FFmpeg not installed",
)
def test_ffmpeg_accepts_real_files(tmp_path):
    for name in ["P1", "V1"]:
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=size=64x64:rate=24:d=6",
                "-c:v",
                "png",
                str(tmp_path / f"{name}.mov"),
            ],
            check=True,
            timeout=15,
        )
    for step in [301, 302]:
        name, blob = next(iter(run(step).files.items()))
        path = tmp_path / name
        path.write_bytes(blob)
        args = ["-show_chapters"] if step == 302 else ["-count_frames", "-show_streams"]
        result = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-of", "json", *args, str(path)], timeout=15
            )
        )
        if step == 301:
            assert int(result["streams"][0]["nb_read_frames"]) == 120
        else:
            assert [float(c["end_time"]) for c in result["chapters"]] == [2.0, 5.0]
