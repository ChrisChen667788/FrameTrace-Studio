"""Release checks for the editing desk. All fixtures live under pytest tmp_path."""

import csv
import hashlib
import math
import wave
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageChops
from pydantic import ValidationError

from frametrace import media
from frametrace.film import Sequence, derive, recut, mount
from frametrace.projects import extract, sample, Project, validate_change, check
from frametrace.store import Store, Stale


def fixture():
    return extract("技术说明", ["先观察，再判断，最后记录。第二件有六个孔。"])


def one(**values):
    project = fixture().model_dump()
    project["shots"] = project["shots"][:1]
    project["voice"] = False
    project["shots"][0].update(values)
    return project


def shot(**values):
    return media._validate(one(**values))[0]


def make_store(tmp_path):
    with patch.object(Store, "submit", return_value=None):
        store = Store(tmp_path)
        store.close()
    return store


def test_cut_sequence(tmp_path):
    store = make_store(tmp_path)
    original = fixture()
    img = b"test-scene"
    key = hashlib.sha256(img).hexdigest() + ".png"
    original.shots[1].asset = key
    before = len(store.listing())
    pid = store.create(original)
    assets = tmp_path / pid / "assets"
    assets.mkdir(parents=True)
    (assets / key).write_bytes(img)
    app = FastAPI()
    mount(app, lambda: store)
    cmd = Sequence(
        title="短版", rows=[{"ref": "S02"}, {"card": "图例说明"}, {"ref": "S02"}]
    )
    with TestClient(app) as client:
        result = client.post(f"/api/film/{pid}/1/sequence", json=cmd.model_dump())
    assert result.status_code == 200, result.text
    v = result.json()
    assert v["pid"] != pid
    assert [x["id"] for x in v["data"]["shots"]] == ["S01", "S02", "S03"]
    assert v["data"]["shots"][0]["quote"] == original.shots[1].quote
    assert v["data"]["shots"][1]["source"].startswith("剪辑新增")
    assert v["data"]["shots"][2]["origin"] == f"{pid}:R1:S02"
    assert (tmp_path / v["pid"] / "assets" / key).read_bytes() == img
    assert store.read(pid) == (1, original)
    (assets / key).write_bytes(b"altered")
    with pytest.raises(ValueError, match="素材已改变"):
        derive(store, pid, 1, cmd)
    assert len(store.listing()) == before + 2
    with pytest.raises(Stale):
        derive(store, pid, 2, cmd)
    original.shots[0].locked = True
    with pytest.raises(ValueError, match="锁定"):
        recut(original, cmd, pid, 1)
    with pytest.raises(ValueError, match="工况"):
        recut(sample("heat"), cmd, pid, 1)


def test_cut_clause():
    a = fixture()
    t = a.shots[0].quote
    i = t.index("，") + 1
    cmd = Sequence(
        title="第二版",
        rows=[dict(ref="S01", span=pair) for pair in [(0, i), (i, len(t))]],
    )
    b = recut(a, cmd, "e" * 32, 7)
    assert "".join(x.quote for x in b.shots) == t
    assert all(x.source == a.shots[0].source for x in b.shots)
    assert b.shots[1].origin.endswith(f":S01[{i}:{len(t)}]")
    with pytest.raises(ValueError):
        recut(a, Sequence(title="错", rows=[dict(ref="S01", span=(0, 1))]), "e" * 32, 7)
    a.shots[0].caption = "独立字幕"
    with pytest.raises(ValueError, match="切句"):
        recut(a, cmd, "e" * 32, 7)
    c = b.model_copy(deep=True)
    c.shots[1].origin = ""
    with pytest.raises(ValueError):
        validate_change(b, c)


def test_caption_track(tmp_path):
    original = shot(narration="二十千瓦。")
    modified = shot(narration="二十千瓦。", caption="20 kW")
    with patch.object(media, "_speak", return_value=b"\x01\x07" * 48000) as synth:
        first = media._audio(original, tmp_path, True)
        second = media._audio(modified, tmp_path, True)
        assert first[1] == second[1]
        assert second[0] == [(5, 29, "20 kW")]
        assert synth.call_count == 1
        alt = media._audio(
            shot(narration="二十千瓦。", caption="第一段。" * 11), tmp_path, True
        )
        assert alt[2] and alt[1] == first[1]
    assert any("数字" in e for e in check(Project.model_validate(one(caption="91"))))
    with pytest.raises(ValidationError):
        Project.model_validate(one(caption="字" * 101))


def test_lexicon_and_rate(tmp_path):
    rules = {"kW": "千瓦", "kW/K": "千瓦每开尔文", "千瓦": "替换错误"}
    assert media.pronounce("kW/K 和 kW", rules) == "千瓦每开尔文 和 千瓦"
    with patch.object(media, "_speak", return_value=b"\x04\x01" * 48000) as synth:
        for speed in [150, 150, 230]:
            items = media._audio(
                shot(narration="kW", lexicon=rules, wpm=speed), tmp_path, True
            )
        assert synth.call_count == 2
        synth.assert_called_with("千瓦", 230)
        assert items[0][0][2] == "kW"
    for kw in (dict(wpm=111), dict(lexicon={"": "坏输入"})):
        with pytest.raises(ValidationError):
            Project.model_validate(one(**kw))


def test_frame_budget(tmp_path):
    s = shot(lead=12, window=120, narration="第一句。")
    spans, raw, *_ = media._audio(s, tmp_path, False)
    assert spans[0][0] == 12 and len(raw) == 120 * media.FRAME_BYTES
    with patch.object(media, "_speak", return_value=b"\x01\x02" * 240000):
        with pytest.raises(media.TimingError, match="超出固定时窗"):
            media._audio(s, tmp_path, True)
    with pytest.raises(ValidationError):
        Project.model_validate(one(window=71))


def test_reveal_steps():
    colors = media.PALETTES["paper"]
    frame, _ = media._base({"title": "分步"}, shot(motion="steps"), colors, "steps")
    active = []
    for t in (0.1, 0.52, 0.99):
        sample = frame.copy()
        media._reveal(sample, colors, t)
        changed = ImageChops.difference(sample, frame)
        active.append(
            [
                i
                for i in range(3)
                if changed.crop((630, 208 + i * 106, 1180, 306 + i * 106)).getbbox()
            ]
        )
    assert active == [[0], [0, 1], [0, 1, 2]]
    with pytest.raises(ValidationError):
        Project.model_validate(one(motion="steps", text="只有一句"))
    with pytest.raises(ValidationError):
        Project.model_validate(one(motion="steps", asset="0" * 64 + ".png"))


def test_indexer_projection():
    colors = media.PALETTES["paper"]
    pixels = []
    for t in [0, 0.5, 1]:
        deg, points = media._indexer(t)
        assert deg == pytest.approx(45 * t)
        assert len(points) == 8
        assert all(
            math.hypot(x, y) == pytest.approx(1) and z == 0 for x, y, z in points
        )
        assert math.degrees(math.atan2(points[0][1], points[0][0])) == pytest.approx(
            -deg
        )
        frame = Image.new("RGB", (1280, 720))
        media._draw_disk(frame, colors, t)
        pixels.append(frame.tobytes())
    assert len(set(pixels)) == 3


def test_insert_trim(tmp_path):
    src = tmp_path / "proxy.mp4"
    media._run(
        media.FF
        + [
            "-f",
            "lavfi",
            "-i",
            "color=red:size=320x180:r=24:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "color=blue:size=320x180:r=24:d=0.5",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0",
            "-c:v",
            "libx264",
            str(src),
        ]
    )
    frame = next(media._background(src, 24, 12))
    r, g, b = frame.getpixel((304, 171))
    assert b > 200 and r < 20
    assert media._insert_age(src, 12, 24) == 12
    with pytest.raises(ValueError):
        media._insert_age(src, 24, 24)
    with pytest.raises(ValidationError):
        Project.model_validate(one(in_frame=1))


def test_cuts_sheet(tmp_path):
    path = tmp_path / "cuts.csv"
    a = {**shot(note="=1+1"), "start_frame": 0, "end_frame": 72}
    b = {**shot(note="停顿, 校对"), "start_frame": 72, "end_frame": 150}
    media._cuts(path, [a, b])
    with path.open(encoding="utf-8-sig") as f:
        _, r1, r2 = list(csv.reader(f))
    assert r1[-1] == "'=1+1" and r2[-1] == "停顿, 校对"
    assert r1[3] == r2[2] == "72"


def test_web_tracks():
    v = media.captions_vtt("1\n00:00:00,500 --> 00:00:02,000\nA<B --> C\n\n")
    assert "00:00:00.500 --> 00:00:02.000" in v and "&lt;" in v
    ch = media.chapters_vtt(
        [
            dict(id="S01", title="同一秒 --> 转场", start_frame=0, end_frame=24),
            dict(id="S02", title="标题", start_frame=24, end_frame=48),
        ]
    )
    assert (
        ch.startswith("WEBVTT")
        and ch.count("-->") == 2
        and ch.count("00:00:01.000") == 2
    )
    with pytest.raises(ValueError):
        media.captions_vtt("bad")


def test_voice_master(tmp_path):
    raw = tmp_path / "test.pcm"
    out = tmp_path / "narration.wav"
    raw.write_bytes(b"\x01\x02" * 96000)
    m = media._master(raw, out, 48)
    with wave.open(str(out)) as reader:
        assert reader.getparams()[:4] == (1, 2, 48000, 96000)
        assert reader.readframes(96000) == raw.read_bytes()
    assert m["samples"] == 96000 and m["sha256"] == media._hash(out)
    with pytest.raises(ValueError):
        media._master(raw, out, 49)


def test_caption_readability():
    risks = media._readability(
        "S03", [(0, 11, "短"), (12, 24, "七个字在半秒内"), (24, 36, "六字无需提示")], 72
    )
    assert [x["start_frame"] for x in risks] == [72, 84]
    assert risks[1]["id"] == "S03" and risks[1]["cps"] > 12


def test_contact_sheet(tmp_path):
    p = fixture().model_dump()
    p["voice"] = False
    p["shots"][0].update(motion="steps", caption="独立字幕", window=96)
    p["shots"][1].update(motion="indexer")
    out = tmp_path / "output"
    r = media.render(p, out, tmp_path / "cache")
    assert len(r["checks"]["sample_frames"]) == 6
    assert "narration.wav" not in r["deliverables"]
    assert len(r["deliverables"]) == 4
    for name in r["deliverables"]:
        assert (out / name).is_file()
    assert (out / "captions.vtt").read_text().find("独立字幕") >= 0
    assert r["shots"][1]["start_frame"] == 96
    with Image.open(out / "contact.jpg") as im:
        assert im.size == (1032, 472)
    with pytest.raises(ValueError):
        media._contact(b"missing", [0, 1, 2])
