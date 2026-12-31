"""Synthetic counterexamples only. No listener evidence is produced by these tests."""

import json

import pytest

from frametrace.decision_local import listen, onsets, retime
from frametrace.decision_local.__main__ import main
from frametrace.decision_local.files import digest


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data))


@pytest.fixture
def pair(tmp_path, monkeypatch):
    for i, name in enumerate(("first", "second", "take"), 1):
        listen.write_wave(tmp_path / f"{name}.wav", bytes([i, 0]) * (16000 + i))
    model = tmp_path / "mock"
    model.write_text("fixture")
    monkeypatch.setattr(
        retime,
        "recognize",
        lambda *_: [
            {"word": "valve", "sample": 800},
            {"word": "valve", "sample": 8000},
        ],
    )

    def line(key, clip):
        return {
            "id": key,
            "wav": clip + ".wav",
            "caption": "valve then valve",
            "anchors": [
                {
                    "word": "valve",
                    "occurrence": 2,
                    "event": key,
                    "correction": 8300,
                    "reviewer": "editor",
                    "forced": 7900,
                    "manual": 9100,
                    "action": 12 if key == "a" else 36,
                }
            ],
        }

    for fps in ("24", "30"):
        data = {
            "fps": fps,
            "language": "en",
            "lines": [line("a", "first"), line("b", "second")],
            "replace": line("a", "take"),
        }
        retime.retime(data, tmp_path, model, tmp_path / fps)
    source, also = tmp_path / "24/proposal", tmp_path / "30/proposal"
    packet = tmp_path / "packet"
    manifest = onsets.prepare(source, packet, also=also)
    marks = read(packet / "marks.json")
    assert manifest["p95_ms"] is None and all(
        row["sample"] is None for row in marks["marks"]
    )
    marks["reviewer"] = "measurement-fixture"
    for row in marks["marks"]:
        row["sample"] = 7900
    return source, also, packet, marks


def test_blind_marking_and_comparison_without_asr(pair):
    source, also, packet, ballot = pair
    task = read(packet / "task.json")
    assert task["targets"] == [
        {"word": "valve", "occurrence": 2, "event": k, "line": k} for k in ("a", "b")
    ]
    assert set(task) == {"format", "sources", "hz", "lines", "targets"}
    assert not any(
        k in (packet / "task.json").read_text()
        for k in ("native", "forced", "correction", "nearest")
    )
    result = onsets.compare(source, packet, ballot, also=also)
    assert not result["independent_acceptance"] and result["active"] == "original"
    for r in result["results"]:
        assert r["p95_ms"] == {"native": 6.25, "effective": 25, "forced": 0}
        assert [x["frame_error"] for x in r["events"]] == (
            [0, 0] if r["fps"] == "24" else [1, 1]
        )
        assert not r["issues"]
    ballot["marks"][1]["sample"] = 7100
    # The word is within 80 ms at both frame rates, but the 30 fps action is too far.
    first, second = onsets.compare(source, packet, ballot, also=also)["results"]
    assert first["p95_ms"]["effective"] == 75
    assert second["events"][1]["frame_error"] == 3 and second["listen"] == ["b"]
    assert second["issues"] == ["关键动作偏差超过一帧"]


@pytest.mark.parametrize(
    "problem",
    [
        "word",
        "frame",
        "audio",
        "wrong_take",
        "missing",
        "order",
        "range",
        "bool",
        "reviewer",
        "package",
        "conflict",
    ],
)
def test_wrong_source_and_invalid_returns_refused(pair, problem):
    source, also, packet, ballot = pair
    if problem in ("word", "frame"):
        f = source / "timeline.json"
        body = read(f)
        if problem == "word":
            body["cues"][0]["words"][1]["word"] = "another"
        else:
            body["actions"][0]["nearest"] += 1
        write(f, body)
    elif problem == "audio":
        listen.write_wave(source / "track.wav", b"\x21\x00" * 32005)
    elif problem == "wrong_take":
        also = also.parent / "original"
    elif problem == "missing":
        ballot["marks"].pop()
    elif problem == "order":
        ballot["marks"].reverse()
    elif problem == "range":
        ballot["marks"][0]["sample"] = 16003
    elif problem == "bool":
        ballot["marks"][0]["sample"] = True
    elif problem == "reviewer":
        ballot["reviewer"] = ""
    elif problem == "package":
        (packet / "line-002.wav").unlink()
    elif problem == "conflict":
        body = read(packet / "task.json")
        body["targets"][0]["occurrence"] = 1
        write(packet / "task.json", body)
    with pytest.raises(ValueError):
        onsets.compare(source, packet, ballot, also=also)


def test_cli_returns_distinct_codes_preserves_time_source(pair, tmp_path, capsys):
    source, also, _, ballot = pair
    before = {k: digest(k) for k in source.iterdir()}
    folder = tmp_path / "cli"
    options = ["--source", str(source), "--also", str(also)]
    assert main(["onset-pack", *options, "--output", str(folder)]) == 0
    assert json.loads(capsys.readouterr().out)["task"] == ballot["task"]
    cmd = [
        "onset-check",
        *options,
        "--packet",
        str(folder),
        "--input",
        str(folder / "marks.json"),
    ]
    assert main(cmd) == 2
    write(folder / "marks.json", ballot)
    assert main(cmd) == 0
    ballot["marks"][0]["sample"] = 200
    write(folder / "marks.json", ballot)
    assert main(cmd) == 3
    assert before == {k: digest(k) for k in source.iterdir()}


def test_nearest_rank_tail_is_reported_and_native_error_not_hidden():
    targets = [{"event": str(n)} for n in range(20)]
    marks = [{"event": str(n), "sample": 4000} for n in range(20)]
    rows = [
        (
            {
                "native": n * 16000 + 5500,
                "effective": n * 16000 + (5280 if n < 19 else 6000),
            },
            n * 16000,
            (n + 1) * 16000,
            n * 10 + (3 if n < 19 else 4),
        )
        for n in range(20)
    ]
    track = {"fps": "10", "events": targets, "timing": rows, "last_frame": 199}
    result = onsets._measure(track, marks)
    assert result["p95_ms"] == {"native": 93.75, "effective": 80}
    assert "19" in result["listen"]
    rows[0][0]["effective"] += 1
    result = onsets._measure(track, marks)
    assert result["p95_ms"]["effective"] == 80.0625 and result["issues"]


def audition(tmp_path, monkeypatch, n=2):
    monkeypatch.setattr(
        listen,
        "synthesize",
        lambda locale, text: b"\x07\x00" * 100 if text == "a" else b"\x09\x00" * 200,
    )
    root = tmp_path / "audition"
    terms = [
        {
            "id": f"t{i}",
            "aliases": [f"t{i}"],
            "full": "a",
            "zh": "a",
            "en": "a",
            "phonetic": "a",
        }
        for i in range(n)
    ]
    sentences = [
        {"locale": "en", "parts": ["x", {"alias": f"t{i}"}, {"alias": "t0"}]}
        for i in range(n)
    ]
    report = listen.listen({"terms": terms, "sentences": sentences}, root)
    votes = {p.name: True for p in root.glob("*.wav")}
    return root, {
        "round": 1,
        "manifest": report["manifest"],
        "votes": votes,
        "reviewer": "fixture",
    }


def test_status_validates_every_term_and_links_both_rounds(tmp_path, monkeypatch):
    root, ticket = audition(tmp_path, monkeypatch, 30)
    args = ["review-status", "--source", str(root), "--expected", ticket["manifest"]]
    assert main(args) == 3
    a = listen.review(root, ticket)
    assert a["passed"] and main(args) == 3
    listen.review(root, dict(ticket, round=2, reviewer="fixture2"))
    assert main(args) == 0
    status = listen.status(root, ticket["manifest"])
    assert len(status["locations"]) == 60 and status["unique_selected_terms"] == 30
    assert (
        status["files_per_round"] == 60
        and status["first_bound"]
        and status["distinct_reviewer_codes"] == 2
    )
    assert (
        not status["issues"]
        and not status["independent_acceptance"]
        and status["audio_checked_by_human"] is None
    )
    write(root / "round-1.json", dict(ticket, reviewer="edited"))
    with pytest.raises(ValueError, match="首轮记录"):
        listen.status(root, ticket["manifest"])


@pytest.mark.parametrize("bad", ["legacy", "same", "relisten"])
def test_legacy_or_same_review_or_failed_term_remains_visible(
    tmp_path, monkeypatch, bad
):
    root, ticket = audition(tmp_path, monkeypatch)
    listen.review(root, ticket)
    second = dict(
        ticket, round=2, reviewer="ＦＩＸＴＵＲＥ" if bad == "same" else "checker"
    )
    if bad == "legacy":
        write(root / "round-2.json", second)
    else:
        if bad == "relisten":
            second["votes"]["term-001.wav"] = False
        listen.review(root, second)
    report = listen.status(root, ticket["manifest"])
    assert "已选术语不足 30 个" in report["issues"]
    if bad == "legacy":
        assert not report["first_bound"] and "旧次轮" in report["issues"][0]
    elif bad == "same":
        assert (
            report["distinct_reviewer_codes"] == 1
            and "代号相同" in report["issues"][-1]
        )
    else:
        assert (
            report["relisten"] == ["term-001.wav"]
            and len(report["affected_locations"]) == 3
        )


@pytest.mark.parametrize(
    "broken", ["type", "missing", "rejected", "duplicate", "position", "pin", "samples"]
)
def test_no_partial_ballot_on_invalid_first_round_or_audio(
    tmp_path, monkeypatch, broken
):
    root, ticket = audition(tmp_path, monkeypatch)
    if broken in ("position", "samples"):
        document = read(root / "listen.json")
        if broken == "position":
            document["lines"][0]["terms"][0]["start"] -= 1
        else:
            document["lines"][0]["samples"] += 1
        write(root / "listen.json", document)
        ticket["manifest"] = digest(root / "listen.json")
    elif broken == "pin":
        ticket["manifest"] = "0" * 64
    else:
        ballot = dict(ticket)
        if broken == "type":
            ballot["round"] = True
        if broken == "missing":
            del ballot["reviewer"]
        if broken == "rejected":
            ballot["votes"] = dict(ticket["votes"])
            ballot["votes"]["term-001.wav"] = False
        if broken == "duplicate":
            ballot["extra"] = True
        write(root / "round-1.json", ballot)
    with pytest.raises(ValueError):
        listen.review(root, dict(ticket, round=2))
    assert not (root / "round-2.json").exists()
