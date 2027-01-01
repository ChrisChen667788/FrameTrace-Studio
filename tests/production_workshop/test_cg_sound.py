import json
import wave

import pytest

from frametrace import cg_sound as snd
from frametrace import cg_sound_mix as mix
from tools.cg_sound_synth import script, synth

ROW = {"id": 1, "text": "电机。", "pinyin": "dian4 ji1 ."}
SECOND = ROW | {"id": 2}


def fake(folder, row, *, level=5, voice="test"):
    folder.mkdir(exist_ok=True)
    p = folder / f"{row['id']:03d}.wav"
    with wave.open(str(p), "wb") as f:
        f.setparams((1, 2, 24000, 0, "NONE", ""))
        f.writeframes(bytes([level, 0]) * 3000)
    receipt = row | {
        "sha256": snd.digest(p),
        "model": "test",
        "presets": "a",
        "vocab": "b",
        "samples": 3000,
        "voice": voice,
        "speed": 1,
    }
    p.with_suffix(".json").write_text(json.dumps(receipt))
    return p


def test_script():
    assert script([ROW]) == [ROW]
    for rows in ([ROW, ROW], [ROW | {"text": "2台"}], [ROW | {"ref": "bad"}], []):
        with pytest.raises(ValueError):
            script(rows)


@pytest.mark.parametrize(
    "pron", ["dian4 .", "dian4 ji .", "dian4 ji1 ?", "dian4 ji6 ."]
)
def test_phonetic(pron):
    with pytest.raises(ValueError):
        script([ROW | {"pinyin": pron}])


def test_voice(tmp_path):
    for voice, speed in (("untrusted", 1), ("zf_xiaoni", 2.1)):
        with pytest.raises(ValueError):
            synth([ROW], None, None, None, voice, tmp_path, speed)


def test_take(tmp_path):
    p = fake(tmp_path, ROW)
    assert snd.checked_take(tmp_path, ROW)[0] == p
    with pytest.raises(ValueError):
        snd.checked_take(tmp_path, ROW | {"text": "电力。"})
    p.write_bytes(p.read_bytes()[:-2])
    with pytest.raises(ValueError):
        snd.checked_take(tmp_path, ROW)


def test_replace(tmp_path):
    base = tmp_path / "base"
    patch = tmp_path / "patch"
    a = fake(base, ROW)
    b = fake(base, SECOND)
    c = fake(patch, SECOND, level=7)
    result = snd.select_takes([ROW, SECOND], base, {2: patch})
    assert [r[0] for r in result] == [a, c]
    assert result[1][1]["replaces"] == snd.digest(b)
    with pytest.raises(ValueError):
        snd.select_takes([ROW, SECOND], base, {2: base})
    with pytest.raises(ValueError):
        snd.select_takes([ROW, SECOND], base, {3: patch})


def test_continuity(tmp_path):
    fake(tmp_path, ROW)
    fake(tmp_path, SECOND, voice="other")
    with pytest.raises(ValueError):
        snd.select_takes([ROW, SECOND], tmp_path, {})


def test_place():
    a, b, c, d = snd.place([100000, 130000, 100000, 130000])
    assert a[0] >= 9 and b[0] - a[1] >= 10 and b[1] <= 231
    assert c[0] - a[0] == d[0] - b[0] == 240
    with pytest.raises(ValueError):
        snd.place([400000, 80000])
    with pytest.raises(ValueError):
        snd.place([3000])


def test_subtitles():
    from tools.fusion_titles import timecode

    for frame in range(1441):
        assert timecode(snd.timecode(frame)) == frame
    assert snd.subtitles([(2, 7)], ["电机"], vtt=True).startswith("WEBVTT")
    with pytest.raises(ValueError):
        snd.subtitles([(2, 7)], ["<bad>"])


def test_old_cues():
    text = snd.subtitles([(1, 10), (20, 32)], ["甲", "乙"])
    assert snd.cues_of(text) == [(1, 10, "甲"), (20, 32, "乙")]
    with pytest.raises(ValueError):
        snd.cues_of(text.replace(snd.timecode(20), snd.timecode(4)))
    with pytest.raises(ValueError):
        snd.cues_of(text.replace("00:00:", "00:99:"))


def test_replay():
    events = [{"t": 0.25, "released_j": 0.2}, {"t": 0.5, "released_j": 0.1}]
    hits = snd.map_contacts(events, [(0, 0, 0.5), (240, 0.25, 1)])
    assert len(hits) == 3 and len({i["event"] for i in hits}) == 2
    assert hits[1]["sample"] == 240 * snd.SPF


def simulation(path):
    data = {
        "fps": 24,
        "events": [{"t": 0.4, "pair": [4, 6], "released_j": 0.1}],
        "frames": [
            {"t": 0.40, "particles": [{"id": 6, "x": -0.4}, {"id": 4, "x": -0.2}]}
        ],
    }
    path.write_text(json.dumps(data))


def test_pan(tmp_path):
    path = tmp_path / "physics.json"
    simulation(path)
    result = snd.replay(path)
    assert result["source_sha256"] == snd.digest(path)
    assert result["events"][0]["pan"] == pytest.approx(-0.195)
    path.write_text(path.read_text().replace('"id": 4', '"id": 5'))
    with pytest.raises(ValueError):
        snd.replay(path)


@pytest.mark.parametrize("e", [-1, float("nan"), float("inf")])
def test_energy(e):
    with pytest.raises(ValueError):
        snd.map_contacts([{"t": 0, "released_j": e}], [(0, 0, 1)])


def example():
    cue = [(1, 8), (10, 17)]
    edit = {
        "fps": 24,
        "rate": 48000,
        "samples_per_channel": 480000,
        "events": [],
        "takes": [
            {
                "id": i,
                "start_frame": a,
                "end_frame": b,
                "start_sample": a * snd.SPF,
                "end_sample": b * snd.SPF,
            }
            for i, (a, b) in enumerate(cue, 1)
        ],
    }
    return edit, snd.subtitles(cue, ["甲", "乙"])


def test_boundaries():
    edit, srt = example()
    assert len(snd.check_edit(edit, srt)) == 2
    edit["takes"][0]["end_sample"] += 1
    with pytest.raises(ValueError):
        snd.check_edit(edit, srt)


def test_envelope():
    assert mix.duck_windows(50000, [(2, 3000), (30000, 49000)], 0.3) == [
        (0, 2, 3000, 17400),
        (21360, 30000, 49000, 50000),
    ]
    with pytest.raises(ValueError):
        mix.duck_windows(500, [(0, 800)], 0.3)
    with pytest.raises(ValueError):
        mix.duck_windows(500, [(0, 100)], 1.2)


def test_reconstruction():
    assert mix.residual(-1, 1) == 1
    with pytest.raises(ValueError):
        mix.residual(-2, 1)
    with pytest.raises(ValueError):
        mix.residual(0, 100)


def test_loudness():
    valid = {"i": -16, "tp": -2, "lra": 5}
    assert snd.loudness(valid)
    for field in ({"tp": 0}, {"i": -31}, {"lra": float("nan")}):
        with pytest.raises(ValueError):
            snd.loudness(valid | field)


def test_gap():
    assert len(mix.gap_check([0, 350, -360, 0], [(1, 3)])) == 1
    for samples in ([1, 500, 400, 0], [0, 0, 0, 0], [0, 600, 500, 300]):
        with pytest.raises(ValueError):
            mix.gap_check(samples, [(1, 3)])


def test_transcript():
    result = snd.asr_review([ROW], [{"id": 1, "observed": "电 级 。"}], ["电机"])
    assert result["cer"] == 0.5 and result["cues"][0]["missing"] == ["电机"]
    assert result["human_review"] is True
    with pytest.raises(ValueError):
        snd.asr_review([ROW], [], [])


def test_binding(tmp_path):
    p = tmp_path / "cache"
    simulation(p)
    edit, srt = example()
    edit.update(snd.replay(p))
    with pytest.raises(ValueError, match="等长"):
        snd.check_edit(edit, srt, p)
    bounds = snd.place([120000] * 12)
    edit["samples_per_channel"] = 60 * snd.RATE
    edit["takes"] = [
        {
            "id": i,
            "start_frame": a,
            "end_frame": b,
            "start_sample": a * snd.SPF,
            "end_sample": b * snd.SPF,
        }
        for i, (a, b) in enumerate(bounds, 1)
    ]
    srt = snd.subtitles(bounds, ["测试"] * 12)
    snd.check_edit(edit, srt, p)
    p.write_text(p.read_text() + " ")
    with pytest.raises(ValueError):
        snd.check_edit(edit, srt, p)
    with pytest.raises(ValueError):
        snd.check_edit(edit, srt)


def test_manifest(tmp_path):
    for name in (
        "narration.srt",
        "narration.vtt",
        "narration.wav",
        "plant.wav",
        "mix.wav",
        "edit.json",
    ):
        (tmp_path / name).write_bytes(b"abc")
    bundle = snd.manifest(tmp_path, ["narration", "plant"])
    assert not bundle["signed_off"] and bundle["review_required"]
    assert snd.verify_manifest(tmp_path, bundle)
    (tmp_path / "mix.wav").write_bytes(b"def")
    with pytest.raises(ValueError):
        snd.verify_manifest(tmp_path, bundle)
