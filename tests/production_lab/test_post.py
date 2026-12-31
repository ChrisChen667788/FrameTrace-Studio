"""Functional assertions for every post-production action. No service or live files."""

import base64
import csv
import io
import json
import math
import struct
import wave
from xml.etree import ElementTree as ET

import pytest

from frametrace.production_lab import post
from frametrace.production_lab.core import checked_files, encode, validate
from frametrace.production_lab.post_audio import demo, wav_bytes

CASES = {f.step: f for f in post.features()}


def run(i, **changes):
    f = CASES[i]
    d = f.example | changes
    validate(f, d)
    before = encode(d)
    result = f.run(d)
    assert encode(d) == before
    assert checked_files(result.files)
    return result


def body(result):
    return next(iter(result.files.values()))


def table(i, **changes):
    return list(csv.reader(io.StringIO(body(run(i, **changes)).decode("utf-8-sig"))))[
        1:
    ]


def pcm(result):
    with wave.open(io.BytesIO(body(result)), "rb") as w:
        n = w.getnframes()
        assert n == result.data["frames"]
        return [x[0] for x in struct.iter_unpack("<h", w.readframes(n))]


def raw(*s):
    return base64.b64encode(wav_bytes(8000, 1, s)).decode()


@pytest.mark.parametrize("step", range(151, 201))
def test_stable_local_exports(step):
    a = run(step)
    b = run(step)
    assert a == b
    assert json.loads(encode(a.data)) == a.data
    filename, content = next(iter(a.files.items()))
    if filename.endswith(".svg"):
        root = ET.fromstring(content)
        assert root.get("viewBox") == "0 0 1280 720"
        assert any("animate" in el.tag for el in root.iter())
        assert not any(
            t.tag.endswith("script") or "href" in t.attrib for t in root.iter()
        )
    if filename.endswith(".json"):
        assert json.loads(content) == a.data
    if filename.endswith(".wav"):
        assert pcm(a)


@pytest.mark.parametrize(
    ("step", "bad"),
    [
        (151, {"fps": 29.97}),
        (152, {"end": 61}),
        (153, {"delta": -25}),
        (154, {"delta": 100}),
        (155, {"right_id": "Pump"}),
        (156, {"segments": [{"duration": 20, "numerator": -1, "denominator": 1}]}),
        (157, {"switches": [{"at": 0, "reel": "Unknown"}]}),
        (158, {"offset": -30}),
        (159, {"duration": 60}),
        (160, {"fps": -24}),
        (161, {"arc": 0}),
        (162, {"path": [[0, 0, 0], [0, 0, 0]]}),
        (
            163,
            {
                "keys": [
                    {"frame": 0, "yaw": 0, "pitch": 0},
                    {"frame": 10, "yaw": 180, "pitch": 0},
                ]
            },
        ),
        (164, {"max_lens": 69}),
        (165, {"stop": 1000}),
        (
            166,
            {
                "poses": [
                    {"frame": 0, "lens": 22, "target": [0, 1, 0], "eye": [0, 0, 0]}
                ]
            },
        ),
        (167, {"radius": 3}),
        (168, {"tolerance": -1}),
        (
            169,
            {
                "poses": [
                    {"frame": 0, "lens": 22, "target": [0, 1, 0], "eye": [0, 1, 0]}
                ]
            },
        ),
        (
            170,
            {"poses": [{"frame": 0, "lens": 0, "target": [0, 1, 2], "eye": [0, 1, 0]}]},
        ),
        (171, {"rows": [{"name": "一", "value": 0}]}),
        (172, {"points": [{"second": 1, "value": 4}, {"second": 1, "value": 8}]}),
        (173, {"series": ["A", "B", "C"]}),
        (174, {"initial": 0, "changes": [{"name": "零", "value": 0}]}),
        (175, {"events": [{"name": "作业", "start": 0, "end": 30}] * 9}),
        (176, {"input": 99}),
        (177, {"ceiling": 84}),
        (178, {"points": [{"estimate": 2, "low": 3, "high": 4}] * 2}),
        (179, {"duration_ms": 2}),
        (180, {"labels": [{"name": "A", "x": 300, "y": 40}] * 2}),
        (181, {"cues": [{"text": "<i>A", "start": 0, "end": 90}]}),
        (182, {"speakers": ["A"]}),
        (
            183,
            {"lines": [{"start": 23, "words": [{"text": "{\\pos}", "duration": 100}]}]},
        ),
        (184, {"cues": [{"start": 1, "end": 2, "text": "123456789101112"}]}),
        (185, {"cps": 0}),
        (186, {"terms": [{"term": "磨矿", "reading": "磨矿"}] * 2}),
        (187, {"new_ms": 1521}),
        (
            188,
            {"anchors": [{"source": 100, "target": 0}, {"source": 500, "target": 400}]},
        ),
        (189, {"pairs": [{"script": "12", "heard": ""}]}),
        (
            190,
            {
                "other": [
                    {"start": 0, "end": 80, "text": "A"},
                    {"start": 200, "end": 400, "text": "B"},
                ]
            },
        ),
        (191, {"wav": raw(0, 0, 0)}),
        (192, {"ranges": [{"start": 0, "end": 65}]}),
        (193, {"wav_b": demo(stereo=True)}),
        (194, {"peak_db": 1}),
        (195, {"wav": demo()}),
        (196, {"wav": raw(32767, -32768, -32768)}),
        (197, {"wav": demo()[:-4]}),
        (198, {"allowed": 143}),
        (199, {"wav_a": raw(*([1] * 64))}),
        (200, {"wav_b": demo(), "offset": 0, "db_a": 0, "db_b": 0}),
    ],
)
def test_refuse_unsound_inputs(step, bad):
    with pytest.raises(ValueError):
        run(step, **bad)


def test_edl_and_otio_share_source_timing():
    clips = CASES[160].example["clips"]
    clips[1]["start"] += 12
    edl = body(run(151, clips=clips))
    assert b"00:00:01:00 00:00:04:00 00:00:02:12 00:00:05:12" in edl
    otio = json.loads(body(run(160, clips=clips)))
    pump, gap, valve = otio["tracks"]["children"][0]["children"]
    assert pump["source_range"]["duration"]["value"] == 48
    assert (
        gap["OTIO_SCHEMA"] == "Gap.1" and gap["source_range"]["duration"]["value"] == 12
    )
    assert valve["source_range"]["start_time"]["value"] == 24
    assert valve["media_references"]["DEFAULT_MEDIA"]["name"] == "V1"
    assert b"file://" not in body(run(160))
    with pytest.raises(ValueError):
        run(160, clips=[clips[0], {**clips[1], "start": 47}])


def test_ripple_rejects_damaged_sync_even_if_track_empty_at_gap():
    result = run(152).data
    assert result["lanes"][0]["clips"][-1]["start"] == 48
    d = CASES[152].example["lanes"]
    d[0]["locked"] = True
    with pytest.raises(ValueError):
        run(152, lanes=d)


def test_edit_source_and_record_space_separate():
    a, b = run(153).data["clips"]
    assert (
        a["duration"] == b["start"] == 54 and b["source"] == 30 and b["duration"] == 66
    )
    clips = CASES[154].example["clips"]
    assert run(154).data["clips"] == [clips[0], {**clips[1], "source": 12}]
    c = run(155).data["clips"]
    assert c[0]["duration"] == 12 and c[1]["source"] == 24 and c[1]["duration"] == 36
    assert c[2] == clips[1]
    x = run(158).data
    assert (
        x["video"] == clips
        and x["audio"][1]["start"] == 42
        and x["audio"][1]["source"] == 18
    )
    assert run(158, offset=4).data["audio"][0]["duration"] == 52


def test_mapped_frames_angle_and_transition_endpoints():
    frames = [int(row[1]) for row in table(156)]
    assert frames == [4 + i // 2 for i in range(12)] + [10] * 6 + list(range(10, 0, -1))
    assert [x["source"] for x in run(157).data["clips"]] == [5, 56]
    r = table(159)
    assert r[0] == ["42", "54", "18", "0.0"] and r[-1] == ["53", "65", "29", "1.0"]


def test_camera_path_invariants():
    orbit = [list(map(float, r)) for r in table(161)]
    assert orbit[-1][1:4] == pytest.approx([2000, 600, 0])
    assert all(math.isclose(math.hypot(r[1], r[3]), 2000) for r in orbit)
    assert list(map(float, table(162)[12][1:])) == pytest.approx([1000, 0, 0, 1000])
    assert [float(r[1]) for r in table(163)][::12] == [175, 180, 185]
    for _, z, f in table(164):
        assert float(f) / float(z) == pytest.approx(35 / 2000)
    assert float(table(165)[24][1]) == pytest.approx(1500)


def test_world_to_screen_including_behind_camera():
    assert table(166, point=[0, 0, 0])[0][1:3] == ["960.0", "540.0"]
    assert table(166, point=[0, 0, 4000])[0][-1] == "behind"
    assert table(166, point=[10000, 0, 0])[0][-1] == "outside"
    assert run(167).data["max_correction_mm"] == pytest.approx(1)
    assert run(168).data["measured_mm"] == 2
    assert [r[0] for r in table(168)] == ["0", "4"]
    assert "2" in [r[0] for r in table(168, tolerance=0.1)]


def test_camera_world_axes_and_orthogonality():
    row = table(169, origin=[1, 2, 3])[0]
    assert list(map(float, row[1:7])) == [-299, 2, 3, 1, 2, 3]
    a, b = run(170).data["poses"]
    assert [r[-1] for r in a["matrix_world"]] == [0, -3, 0, 1]
    for pose in (a, b):
        m = pose["matrix_world"]
        for i in range(3):
            for j in range(3):
                assert sum(m[t][i] * m[t][j] for t in range(3)) == pytest.approx(
                    int(i == j)
                )
        for r in m[:3]:
            assert r[3] - r[2] * math.sqrt(
                sum(n[3] ** 2 for n in m[:3])
            ) == pytest.approx(0)


def test_graphics_conserve_values_and_time():
    assert run(171, rows=[{"name": "b", "value": 1}, {"name": "a", "value": 3}]).data[
        "order"
    ] == ["a", "b"]
    coords = run(172).data["coordinates"]
    assert coords[1][0] == pytest.approx(210 + 970 * 0.2)
    assert run(173).data["shares"] == [[0.3, 0.7], [0.6, 0.4]]
    assert run(174).data["cumulative"] == [75, 89, 70]
    assert [row["lane"] for row in run(175).data["blocks"]] == [0, 1, 0]
    assert sum(run(176).data["widths_px"]) == pytest.approx(358)
    assert run(177).data["actual_minus_target"] == [9, -13]
    assert run(178).data["max_span"] == 8


def test_transparent_graphics_have_no_injected_xml():
    svg = body(run(179, title="<script>&"))
    assert (
        b"&lt;script&gt;&amp;" in svg
        and b"<script>" not in svg
        and b'fill="freeze"' in svg
    )
    assert b'width="1280" height="720" rx' not in svg
    x, y, z = run(180).data["positions"]
    assert x["box"][3] < y["box"][1] and z["box"][0] > y["box"][2]


def test_caption_timebases_and_line_breaks():
    assert "00:00:00,080 --> 00:00:01,330" in body(run(181)).decode("utf-8-sig")
    assert "<v 工程师>" in body(run(182)).decode()
    assert "0:00:00.35,0:00:01.82" in body(run(183)).decode()
    parts = run(184).data["cues"]
    assert (
        parts[0]["text"] == "先核对图纸，"
        and parts[0]["end"] == parts[1]["start"]
        and parts[-1]["end"] == 4000
    )
    assert [x["kind"] for x in run(185).data["issues"]] == ["过快", "间隔不足"]


def test_pronunciation_pickup_and_delivery():
    pair = run(186).data["lines"][0]
    assert pair["caption"] == "进入磨矿工序" and pair["spoken"] == "进入磨矿作业工序"
    assert run(187).data["insert"] == [80, 1480]
    assert run(188).data["cues"][0]["start"] == 181
    assert run(189).data["issues"] == [
        {"line": 1, "script": ["12MW"], "transcript": ["12kW"]}
    ]
    t = table(190)
    assert t[0][-1] == "20" and t[-1][4] == "Classification"


def test_audio_windows_and_gain():
    assert pcm(run(191, wav=raw(0, 3, 506, 0, -600, 0, 2), margin=0)) == [506, 0, -600]
    duck = run(192)
    assert duck.data["covered_frames"] == 12
    assert pcm(duck)[24] == round(32767 * 10 ** (-9 / 20))
    assert pcm(
        run(193, wav_a=raw(0, 10, 20, 30), wav_b=raw(40, 50, 60, 70), width=3)
    ) == [0, 10, 35, 60, 70]
    assert max(pcm(run(194))) == round(32767 * 10 ** (-3 / 20))
    assert run(195).data["correlation"] == -1
    edited = pcm(run(196))
    assert abs(sum(edited)) <= len(edited) / 2
    assert table(197) == [["1", "24", "27", "3"]]
    assert run(198).data == {"frames": 144, "seconds": 6.0, "rights_verified": False}
    assert run(199).data["lag_samples"] == 3
    result = run(
        200, wav_a=raw(100, 200), wav_b=raw(300, 400), db_a=0, db_b=0, offset=1
    )
    assert pcm(result) == [100, 500, 400]


def test_reject_ambiguous_match_and_corrupt_riff():
    wave = raw(*([1, -1] * 32))
    with pytest.raises(ValueError):
        run(199, wav_a=wave, wav_b=wave)
    for bad in ("?" * 64, base64.b64encode(b"x" * 100).decode()):
        with pytest.raises(ValueError):
            run(197, wav=bad)
