"""Fixtures only. No TTS, GPU or network."""

import fcntl
import wave

import pytest

from frametrace.cg_cast import API_MODEL, ROUTES
from tools import cg_moss_take as mt
from tools.cg_cast import request


def reel(root):
    out = root / "reel"
    out.mkdir()
    data = {"rows": [], "mix": "c" * 64, "narration": "a" * 64}
    for i in range(1, 13):
        opts = {
            r: {"model": m, "cap_fen": 0, "voice": v}
            for r, m, v in zip(
                ROUTES,
                (API_MODEL, "bf16", "speech-2.8-hd", "manual"),
                ("default", "default", "dry", "unassigned"),
                strict=True,
            )
        }
        task = mt.plan(
            {
                "site": "mill",
                "cue": f"review-{i}",
                "script": "球磨机。",
                "industry": "mining",
                "direction": "普通话",
                "fps": 24,
                "stem_sha256": data["narration"],
                "overrides": [],
                "options": opts,
                "use": "internal",
                "budget_fen": 0,
                "first": i * 45,
                "stop": i * 45 + 36,
            }
        )
        request(task, out / f"{i:02}")
        data["rows"].append(
            {
                "id": i,
                "plan": mt.digest(task),
                "window": task["subject"]["window"],
                "text": "球磨机。",
            }
        )
    mt.dump(out / "reel.json", data)
    mt.dump(root / "reel.sha", mt.digest(data).encode())


def test_reel_and_draft(tmp_path):
    reel(tmp_path)
    doc = mt.inputs(tmp_path)
    assert len(doc["rows"]) == 12
    d = tmp_path / "dest"
    mt.seal(d, doc)
    mt.verify_draft(d, doc, mt.digest(doc))
    with pytest.raises(FileExistsError):
        mt.seal(d, doc)
    (d / "11.txt").write_text("替换")
    with pytest.raises(ValueError):
        mt.verify_draft(d, doc, mt.digest(doc))


@pytest.mark.parametrize(
    "name",
    ["reel.sha", "reel/01/spoken.txt", "reel/11/moss_local.json", "reel/12/plan.json"],
)
def test_reject_mismatch(tmp_path, name):
    reel(tmp_path)
    (tmp_path / name).write_text("错稿")
    with pytest.raises(ValueError):
        mt.inputs(tmp_path)


def test_lock(tmp_path):
    f = tmp_path / "run.lock"
    f.touch()
    with f.open("rb") as h:
        fcntl.flock(h, fcntl.LOCK_EX)
        with pytest.raises(ValueError), mt.idle([tmp_path]):
            pytest.fail("locked")
    with mt.idle([tmp_path]), f.open("rb") as h, pytest.raises(BlockingIOError):
        fcntl.flock(h, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_postflight(tmp_path):
    q = tmp_path / "q"
    q.mkdir()
    f = tmp_path / "post"
    f.mkdir()
    (q / "assembly.mp4").write_bytes(b"mock")
    mt.dump(
        q / "status.json",
        {
            "state": "assembled",
            "job": "a",
            "requested": 1440,
            "verified": 1440,
            "film": {"sha256": mt.sha(q / "assembly.mp4")},
        },
    )
    (f / "inspection-uhd.mp4").write_bytes(b"mock")
    h = mt.sha(f / "inspection-uhd.mp4")
    mt.dump(
        f / "state.json",
        {"identity": {"job": "a", "mix": "b"}, "state": "manual_review", "film": h},
    )
    mt.dump(f / "proof.json", {"film": {"sha256": h}, "frames": [0] * 1440})
    assert mt.finished(q, f, {"job": "a", "mix": "b"}) == h
    with pytest.raises(ValueError):
        mt.finished(q, f, {"job": "a", "mix": "mismatch"})
    (f / "inspection-uhd.mp4").write_bytes(b"changed")
    with pytest.raises(ValueError):
        mt.finished(q, f, {"job": "a", "mix": "b"})


def test_serial_receipt(tmp_path, monkeypatch):
    row = {"id": "11", "text": "球磨机。", "request": "line"}
    rev = ["v", "w"]
    args = (tmp_path, tmp_path, row, "pin", rev, "film", lambda: None)
    wav = tmp_path / "11.wav"

    def create(cmd, **kw):
        assert cmd[-1] == str(wav) and cmd[4:6] == ["--model", "bf16"] and kw["check"]
        with wave.open(str(wav), "wb") as f:
            f.setparams((2, 2, 48000, 0, "NONE", ""))
            f.writeframes(b"\x12\x34" * 2 * 480)
        mt.dump(
            tmp_path / "11.json",
            {
                "profile": "bf16",
                "model": mt.LOCAL["bf16"][0],
                "codec": mt.LOCAL["bf16"][1],
                "revision": "v",
                "codec_revision": "w",
                "reference_provided": False,
                "offline": True,
                "characters": 4,
                "language": "Chinese",
                "seed": 42,
                "stream": False,
                "file": "11.wav",
                "sha256": mt.sha(wav),
                "sample_rate": 48000,
                "channels": 2,
                "frames": 480,
                "duration_s": 0.01,
            },
        )

    monkeypatch.setattr(mt, "run_child", create)
    rec = mt.run_line(*args)
    assert rec["eligible"] is rec["signed_off"] is False
    monkeypatch.setattr(mt, "run_child", lambda *a, **k: pytest.fail("no retry"))
    assert mt.run_line(*args) == rec
    with pytest.raises(ValueError):
        mt.run_line(*args[:3], "new", *args[4:])
    wav.write_bytes(b"bad")
    with pytest.raises(ValueError):
        mt.run_line(*args)
    (tmp_path / "11.receipt.json").unlink()
    with pytest.raises(ValueError):
        mt.run_line(*args)
