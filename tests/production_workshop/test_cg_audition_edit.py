import array
import hashlib
import json
import shutil

import pytest

from frametrace.cg_sound import RATE, digest, subtitles
from tools import cg_audition_desk as desk
from tools import cg_audition_edit as edit


def write(path, **data):
    path.write_text(json.dumps(data, ensure_ascii=False), "utf-8")


def test_preserve_quiet_edges_reject_silence_and_long_pairs():
    z = array.array("h", [0]) * RATE
    with pytest.raises(ValueError):
        edit.trim(z)
    x = array.array("h", [450]) * RATE
    trimmed, removed = edit.trim(z + x + z)
    assert len(trimmed) == RATE * 124 // 100 and sum(removed) + len(trimmed) == RATE * 3
    assert edit.pair(x, x)[1] == 1
    with pytest.raises(ValueError, match="重录"):
        edit.pair(x * 6, x * 6)


def test_only_current_voice_and_actual_input(tmp_path):
    text = "圆筒转动。"
    audio = tmp_path / "01.wav"
    audio.write_bytes(b"A")
    write(
        tmp_path / "01.json",
        n=1,
        text_sha=hashlib.sha256(text.encode()).hexdigest(),
        sha256=digest(audio),
        model="system",
        voice="test",
    )
    with pytest.raises(ValueError, match="稿件"):
        edit.load_take(tmp_path, "minimax", 1, text + "改稿")
    audio.write_bytes(b"B")
    with pytest.raises(ValueError, match="录音"):
        edit.load_take(tmp_path, "minimax", 1, text)
    (tmp_path / "takes").mkdir()
    for ext in ("wav", "mp3"):
        (tmp_path / "takes" / ("01." + ext)).touch()
    with pytest.raises(ValueError, match="格式"):
        edit.load_take(tmp_path, "jimeng", 1, text)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg")
def test_full_wav_through_decoder_meter_and_loudness(tmp_path):
    import random

    gen = random.Random(38)
    x = array.array("h", (gen.randrange(-4600, 4601) for _ in range(RATE)))
    take = tmp_path / "test.wav"
    edit.save(take, x)
    with pytest.raises(FileExistsError):
        edit.save(take, x)
    assert edit.decode(take, 1) == x
    y, info = edit.normalize(x)
    loudness, peak = edit.meter(y)
    assert abs(loudness + 20) < 0.4 and peak <= -1.9 and info["gain_db"] < 0


def fake_review(root, name):
    out = root / name
    out.mkdir()
    (out / "voice.wav").write_bytes(name.encode())
    frames = [(q * 120 + 5, q * 120 + 90) for q in range(12)]
    subtitle = out / "voice.srt"
    (subtitle).write_text(subtitles(frames, ["球磨机"] * 12), "utf-8")
    items = []
    refs = []
    for i in range(1, 13):
        p = out / f"{i:02d}.wav"
        p.write_bytes(f"{name}-{i}".encode())
        items.append(
            {
                "id": i,
                "frames": frames[i - 1],
                "source_frames": frames[i - 1],
                "text": "球磨机",
                "audio": digest(p),
                "trim": [0, 0],
                "tempo": 1,
            }
        )
        refs.append(
            {
                "id": i,
                "transcript": "球磨机" + ("音频由AI生成" if name == "jimeng" else ""),
            }
        )
    common = {"audio": digest(out / "voice.wav"), "fps": 24, "srt": digest(subtitle)}
    write(
        out / "edit.json",
        **common,
        source="source",
        rate=RATE,
        length=60 * RATE,
        rows=items,
        provider=name,
    )
    write(out / "asr.json", **common, cues=refs, model="asr")


def test_separate_key_no_opinions_and_checksums(tmp_path):
    for name in ("original", "minimax", "jimeng"):
        fake_review(tmp_path, name)
    packet = tmp_path / "review"
    form = desk.build(tmp_path, packet)
    key = desk.read(tmp_path / "review-private.json")
    assert key["form"] == form and not key["signed_off"] and key["human_votes"] == 0
    assert sum(x["A"] == "minimax" for x in key["order"]) == 6
    assert key["text_review"]["jimeng"]["cer"] == 0
    page = (packet / "index.html").read_text()
    assert (
        "minimax" not in page and form in page and len(list(packet.glob("*.wav"))) == 36
    )
    assert all(
        digest(packet / f"{i:02d}J.wav") == digest(tmp_path / "jimeng" / f"{i:02d}.wav")
        for i in range(1, 13)
    )
    with pytest.raises(FileExistsError):
        desk.build(tmp_path, packet)
    (tmp_path / "original/03.wav").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="逐句"):
        desk.build(tmp_path, tmp_path / "other")


@pytest.mark.parametrize("case", ["voice", "notice", "offset", "asr"])
def test_refuse_stale_or_stripped_receipts(tmp_path, case):
    fake_review(tmp_path, "jimeng")
    root = tmp_path / "jimeng"
    if case == "voice":
        (root / "voice.wav").write_bytes(b"replaced")
    elif case == "offset":
        rec = desk.read(root / "edit.json")
        rec["rows"][0]["trim"] = [0, 1]
        write(root / "edit.json", **rec)
    else:
        rec = desk.read(root / "asr.json")
        if case == "notice":
            rec["cues"][2]["transcript"] = "球磨机"
        else:
            rec["cues"].pop()
        write(root / "asr.json", **rec)
    with pytest.raises(ValueError):
        desk.inspect_take(root, "jimeng")


def test_require_volume_and_block_symlink(tmp_path, monkeypatch):
    from frametrace import cg_render

    monkeypatch.setattr(cg_render, "checked_volume", lambda: tmp_path)
    root = tmp_path / "projects"
    root.mkdir()
    (root / "alias").symlink_to(tmp_path, target_is_directory=True)
    edit.check_work_paths(root / "work")
    for path in (tmp_path / "other", root / "alias" / "out"):
        with pytest.raises(ValueError):
            edit.check_work_paths(path)
    monkeypatch.setattr(cg_render, "checked_volume", lambda: None)
    with pytest.raises(ValueError):
        edit.check_work_paths(root / "work")
