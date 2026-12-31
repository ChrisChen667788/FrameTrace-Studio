import json

import pytest

from frametrace.decision_local import listen, retime
from frametrace.decision_next import examples


def test_conflicts_selected_brand_and_sequence_reviews(tmp_path, monkeypatch):
    monkeypatch.setattr(
        listen, "synthesize", lambda lang, text: b"\x01\x00" * len(text) * 100
    )
    data = examples()[85]
    data["terms"].append(
        dict(data["terms"][0], id="brand", aliases=["ｑ"], full="Sample", brand=True)
    )
    preview = listen.listen(data, tmp_path / "a")
    assert preview["unresolved"] == [[1, 2]] and preview["clips"] == 2
    assert not (tmp_path / "a/line-001.wav").exists()
    page = (tmp_path / "a/listen.html").read_text()
    assert page.count("<audio ") == 2 and "<button disabled>" in page
    with pytest.raises(ValueError, match="冲突"):
        listen.review(tmp_path / "a", {"manifest": preview["manifest"]})
    data["sentences"][0]["parts"][1]["choice"] = "brand"
    folder = tmp_path / "b"
    ready = listen.listen(data, folder)
    first = json.loads((folder / "listen.json").read_text())["lines"][0]
    term = first["terms"][0]
    assert term["start"] == 200 and term["end"] == 800
    assert term["options"][1]["reading"] == "Sample"
    assert listen.pcm(folder / first["file"])[400:] == listen.pcm(
        folder / "term-002.wav"
    )
    ballot = {
        "manifest": ready["manifest"],
        "reviewer": "test-fixture",
        "round": 1,
        "votes": {"term-002.wav": True, first["file"]: True},
    }
    with pytest.raises(ValueError, match="首轮"):
        listen.review(folder, dict(ballot, round=2))
    with pytest.raises(ValueError, match="逐一"):
        listen.review(folder, dict(ballot, votes={}))
    assert listen.review(folder, ballot)["passed"]
    assert not listen.review(folder, dict(ballot, round=2))["independent_acceptance"]
    with pytest.raises(FileExistsError):
        listen.review(folder, ballot)
    (folder / "term-002.wav").write_bytes(b"changed")
    with pytest.raises(ValueError, match="音轨已变化"):
        listen.review(folder, ballot)


def test_restricted_alias_and_failed_voice_leave_no_files(tmp_path, monkeypatch):
    dest = tmp_path / "a"
    data = examples()[85]
    data["terms"][0]["aliases"] = ["ＡＣＣＯＵＮＴ"]
    with pytest.raises(ValueError):
        listen.listen(data, dest)

    def fail(*args):
        raise OSError("missing voice")

    monkeypatch.setattr(listen, "synthesize", fail)
    with pytest.raises(OSError):
        listen.listen(examples()[85], dest)
    assert not dest.exists()


@pytest.fixture
def audio(tmp_path, monkeypatch):
    for k, size in [("a", 16000), ("b", 16000), ("c", 32000)]:
        listen.write_wave(tmp_path / f"{k}.wav", bytes([ord(k), 0]) * size)
    model = tmp_path / "fixture"
    model.write_text("unit test")
    monkeypatch.setattr(
        retime,
        "recognize",
        lambda *args: [
            {"word": "power", "sample": 1600},
            {"word": "power", "sample": 8000},
        ],
    )

    def line(k, wav):
        return {
            "id": k,
            "wav": wav + ".wav",
            "caption": wav,
            "anchors": [{"word": "power", "occurrence": 2, "event": "marker" + k}],
        }

    data = {
        "lines": [line("one", "a"), line("two", "b")],
        "replace": line("one", "c"),
        "language": "en",
        "fps": "24",
    }
    return model, data


@pytest.mark.parametrize(("fps", "after"), [("24", 60), ("30", 75), ("30000/1001", 75)])
def test_audio_segment_replacement_and_following_actions(tmp_path, audio, fps, after):
    model, data = audio
    out = tmp_path / "result"
    report = retime.retime(dict(data, fps=fps), tmp_path, model, out)
    assert report["shifts"][1]["after"] == after and report["comparison"] is None
    assert (
        "00:00:02,000 --> 00:00:03,000" in (out / "proposal/captions.srt").read_text()
    )
    assert listen.pcm(out / "proposal/track.wav")[64000:] == listen.pcm(
        tmp_path / "b.wav"
    )


def test_real_alignment_judge_keeps_manual_and_forced_channels_separate(
    tmp_path, audio
):
    model, data = audio
    for line in [*data["lines"], data["replace"]]:
        line["anchors"][0].update(
            manual=6100, forced=6300, action=12 if line["id"] == "one" else 36
        )
    report = retime.retime(data, tmp_path, model, tmp_path / "out")
    comparison = report["comparison"]
    assert comparison["p95_ms"] == 118.75 and comparison["active"] == "original"
    assert comparison["channels"]["native"] != comparison["channels"]["forced"]


def test_repeated_or_out_of_range_word_is_rejected(tmp_path, audio):
    model, data = audio
    out = tmp_path / "out"
    anchor = data["replace"]["anchors"][0]
    anchor.pop("occurrence")
    with pytest.raises(ValueError, match="歧义"):
        retime.retime(data, tmp_path, model, out)
    anchor.update(occurrence=1, correction=32000, reviewer="fixture")
    with pytest.raises(ValueError):
        retime.retime(data, tmp_path, model, out)
    assert not out.exists()


def test_audition_html_escapes_pronunciations(tmp_path, monkeypatch):
    monkeypatch.setattr(listen, "synthesize", lambda *_: b"\x01\x00" * 100)
    data = examples()[85]
    data["terms"][0]["zh"] = "<script>unknown()</script>"
    result = listen.listen(data, tmp_path / "listen")
    page = (tmp_path / "listen/listen.html").read_text()
    assert "unknown()</script>" not in page and "&lt;script&gt;" in page
    assert result["manifest"] in page and page.count("data-name=") == 2
