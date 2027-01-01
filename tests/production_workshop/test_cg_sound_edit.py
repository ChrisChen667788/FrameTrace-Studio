"""Offline mixed-language retakes, VFR cuts and explicit legacy-window review."""

import itertools
import json
import sqlite3
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

from frametrace.cg_cast_audio import frame_window, unpack
from frametrace.cg_sound import asr_review
from frametrace.cg_sound_edit import frame_edges, journal, preview, schedule
from frametrace.power_review.common import sha256, wave_data
from tools.cg_sound_edit import main

CLOCK = {
    "time_base": "1/90000",
    "pts": [
        900 + sum((3000, 4500, 3600, 3000)[j % 4] for j in range(i)) for i in range(61)
    ],
}
LAYOUT = {"clock": CLOCK, "ends": [60], "margin": 2000, "gap": 4800}


@pytest.fixture()
def lines(tmp_path):
    rows = []
    for i, (locale, display, spoken) in enumerate(
        [("zh-Hans", "1 台电机", "一台电机"), ("en-US", "2 drives", "Two drives")], 1
    ):
        raw = wave_data(bytes([i, 2]) * 17023, 48000)
        name = f"{i}.wav"
        (tmp_path / name).write_bytes(raw)
        rows.append(
            {
                "id": i,
                "actor": "editor",
                "base": None,
                "locale": locale,
                "text": display,
                "spoken": spoken,
                "file": name,
                "sha256": sha256(raw),
            }
        )
    return rows


def test_multilingual(tmp_path, lines):
    db = tmp_path / "draft.sqlite"
    record = journal(db, lines)
    assert record == journal(db)
    assert record["lines"][0]["spoken"] == "一台电机"
    for update in (
        {"locale": "en_US"},
        {"spoken": "机\n器"},
        {"text": "bad\u202e"},
        {"spoken": "一台电动机"},
        {"file": "../1.wav"},
    ):
        with pytest.raises(ValueError):
            journal(db, [lines[0] | {"base": record["lines"][0]["revision"]} | update])
    assert journal(db) == record
    script = [{"id": 1, "text": "Aモーター"}, {"id": 2, "text": "Café"}]
    output = asr_review(
        script,
        [{"id": 1, "observed": "Aメーター"}, {"id": 2, "observed": "Cafe\u0301"}],
        ["モーター"],
    )
    assert output["cues"][0]["missing"] == ["モーター"]
    assert not output["cues"][0]["matched"] and output["cues"][1]["matched"]


def test_parallel_retake(tmp_path, lines):
    db = tmp_path / "project.sqlite"
    first = journal(db, lines)["lines"]
    wait = Barrier(2)

    def replace(i):
        wait.wait(timeout=5)
        try:
            journal(
                db,
                [
                    lines[0]
                    | {
                        "base": first[0]["revision"],
                        "actor": f"actor{i}",
                        "text": f"{i} 电机",
                    }
                ],
            )
            return "saved"
        except ValueError as exc:
            assert "已有新版本" in str(exc)
            return "conflict"

    with ThreadPoolExecutor(2) as workers:
        assert sorted(workers.map(replace, [1, 2])) == ["conflict", "saved"]
    second = lines[1] | {"base": first[1]["revision"], "text": "Two drives"}
    with pytest.raises(ValueError, match="新版本"):
        journal(db, [second, lines[0]])
    assert len(journal(db)["history"]) == 3
    saved = journal(db, [second])
    assert len(saved["history"]) == 4 and saved["lines"][1]["text"] == "Two drives"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("UPDATE retakes SET revision='changed' WHERE seq=2")
    with pytest.raises(ValueError, match="历史"):
        journal(db)


def test_rational_and_vfr():
    edges = frame_edges({"fps": "30000/1001", "frames": 15000})
    for a in range(0, 14940, 47):
        assert [edges[a], edges[a + 59]] == frame_window("30000/1001", a, a + 59)
    edges = frame_edges(CLOCK)
    windows, total = schedule(lengths=[36000, 50000], **LAYOUT)
    assert (
        edges[0] == 0
        and edges[-1] == total
        and len({b - a for a, b in itertools.pairwise(edges)}) >= 3
    )
    for w in windows:
        a, b = w["frames"]
        assert w["samples"] == [edges[a], edges[b]]
        assert edges[b] >= edges[a] + w["used"] > edges[b - 1]
    assert windows[1]["samples"][0] - windows[0]["samples"][1] >= 4800
    assert (
        windows[0]["samples"][0] >= 2000 and windows[-1]["samples"][1] <= total - 2000
    )
    with pytest.raises(ValueError, match="超窗"):
        schedule(lengths=[100000, 50000], **LAYOUT)


@pytest.mark.parametrize(
    "clock",
    [
        {"fps": 29.97, "frames": 60},
        {"time_base": "1/600", "pts": [0, 30, 30]},
        {"time_base": "1/300", "pts": [0, 3, 2]},
        {"time_base": "1/90000", "pts": [1]},
        {"time_base": "1/90000", "pts": [1, 2]},
        {"fps": "1/1", "frames": 601},
    ],
)
def test_bad_clock(clock):
    with pytest.raises(ValueError):
        frame_edges(clock)


def test_old_windows(tmp_path, lines):
    records = journal(tmp_path / "m.sqlite", lines)["lines"]
    old = "\ufeff1\r\n00:00:00,210 --> 00:00:00,720\r\n1 台电机\r\n\r\n2\r\n00:00:01,000 --> 00:00:01,600\r\nOld drives".encode()
    report, files = preview(records, tmp_path, LAYOUT, old)
    assert not files and report["state"] == "review_required"
    assert report["rows"][0]["old"]["samples"] == [10080, 34560]
    assert report["rows"][1]["text_changed"] and not report["signed_off"]
    accepted = {
        "proposal": report["proposal"],
        "reviewer": "operator",
        "retime": [1, 2],
    }
    for change in [{"retime": [True, 2]}, {"retime": [1]}, {"proposal": "stale"}]:
        with pytest.raises(ValueError):
            preview(records, tmp_path, LAYOUT, old, accepted | change)
    with pytest.raises(ValueError, match="提案"):
        preview(records, tmp_path, LAYOUT | {"margin": 2500}, old, accepted)
    with pytest.raises(ValueError, match="旧字幕"):
        preview(records, tmp_path, LAYOUT, old.replace(b"01,000", b"00,560"))
    saved, files = preview(records, tmp_path, LAYOUT, old, accepted)
    assert saved["state"] == "preview" and not saved["commercial_clearance"]
    pcm = unpack(files["preview.wav"])[2]
    for row in report["rows"]:
        a, b = row["samples"]
        assert pcm[2 * a : 2 * b] == unpack((tmp_path / row["file"]).read_bytes())[
            2
        ].ljust(2 * (b - a), b"\0")
    for ext in ("srt", "vtt"):
        roundtrip, _ = preview(records, tmp_path, LAYOUT, files["preview." + ext])
        assert all(abs(n) <= 24 for r in roundtrip["rows"] for n in r["delta_samples"])
    (tmp_path / "1.wav").write_bytes((tmp_path / "2.wav").read_bytes())
    with pytest.raises(ValueError, match="源文件"):
        preview(records, tmp_path, LAYOUT, old, accepted)


def test_sound_edit_cli(tmp_path, lines, monkeypatch):
    monkeypatch.setattr("tools.cg_sound_edit.storage_root", lambda: None)
    db = tmp_path / "voice.sqlite"
    edit = tmp_path / "edits.json"
    edit.write_text(json.dumps(lines))
    layout = tmp_path / "layout.json"
    layout.write_text(json.dumps(LAYOUT))
    monkeypatch.setattr("os.umask", lambda m: None)

    def run(*args):
        monkeypatch.setattr(sys, "argv", ["cg_sound_edit", *map(str, args)])
        main()

    run("apply", db, edit)
    run("history", db, tmp_path / "history.json")
    output = tmp_path / "preview"
    run("preview", db, output, "--audio", tmp_path, "--layout", layout)
    assert (output / "preview.wav").is_file() and len(
        json.loads((tmp_path / "history.json").read_text())["history"]
    ) == 2
    with pytest.raises(ValueError):
        run("preview", db, output, "--audio", tmp_path, "--layout", layout)


def test_unrelated_database_and_stale_text(tmp_path, lines):
    db = tmp_path / "other.sqlite"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE other(id INTEGER)")
    with pytest.raises(ValueError, match="独立"):
        journal(db, lines)
    with closing(sqlite3.connect(db)) as conn:
        assert list(conn.execute("SELECT name FROM sqlite_master")) == [("other",)]
    records = journal(tmp_path / "m.sqlite", lines)["lines"]
    records[0]["text"] = "changed"
    with pytest.raises(ValueError, match="摘要"):
        preview(records, tmp_path, LAYOUT)
