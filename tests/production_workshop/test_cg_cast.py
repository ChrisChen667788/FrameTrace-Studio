"""Unvoiced calibration tones exercise transport only. No real vote or proxy billing."""

import base64
import io
import json
import math
import shutil
import subprocess
import wave
from array import array
from copy import deepcopy
from datetime import date

import pytest

from frametrace.cg_cast import API_MODEL, ROUTES, intake, jury, minimax_audio, plan
from frametrace.cg_cast_archive import index_files
from frametrace.cg_cast_audio import frame_window, rollback, splice, standardize, unpack
from frametrace.cg_cast_listen import html
from frametrace.cg_cast_similarity import screen
from frametrace.power_review.common import sha256, wave_data
from tools.cg_cast import decide, dump, load, prepare, request

DAY = date(2027, 1, 1)
MASTER = wave_data(bytes(3 * 48000 * 2), 48000)
MAP = dict(zip(ROUTES, "DBAC", strict=True))
PROOF = b"test fixture only"
FF = pytest.mark.skipif(
    not shutil.which("ffmpeg"), reason="requires FFmpeg CPU filters"
)


def brief():
    return {
        "industry": "mining",
        "script": "矿浆流过球磨机。",
        "overrides": [],
        "direction": "普通话，清晰。</script>",
        "site": "internal-demo",
        "cue": "L1",
        "fps": 24,
        "first": 12,
        "stop": 60,
        "stem_sha256": sha256(MASTER),
        "use": "internal",
        "budget_fen": 400,
        "options": {
            k: {"model": m, "voice": v, "cap_fen": 100}
            for k, m, v in zip(
                ROUTES,
                (API_MODEL, "bf16", "speech-2.8-hd", "manual"),
                ("default", "default", "male", "dry-039"),
                strict=True,
            )
        },
    }


def make_wav(pcm, rate=48000, channels=1):
    file = io.BytesIO()
    with wave.open(file, "wb") as f:
        f.setparams((channels, 2, rate, 0, "NONE", ""))
        f.writeframes(pcm)
    return file.getvalue()


def ping(index=0, hz=48000, stereo=0, amplitude=4600):
    raw = array("h", [0] * (hz // 10))
    raw.extend(
        int(amplitude * math.sin(2 * math.pi * (280 + 51 * index) * i / hz))
        for i in range(hz)
    )
    raw.extend([0] * (hz // 10))
    if stereo:
        raw = array("h", (v for s in raw for v in (s, s * stereo)))
    return make_wav(raw.tobytes(), hz, 1 + bool(stereo))


def capture(task, route):
    i = ROUTES.index(route)
    wav = ping(i)
    return wav, {
        "request": task["routes"][route]["request"],
        "actor": "actor" + str(i),
        "producer": "engineer",
        "job": "job" + str(i),
        "voice": task["brief"]["options"][route]["voice"],
        "fee_fen": 50 - 5 * i,
        "audio_sha256": sha256(wav),
        "transcript": task["subject"]["spoken"],
        "recognizer": "test-only",
        "grant": {
            "owner": "owner",
            "speaker": "actor" + str(i),
            "site": "internal-demo",
            "use": "internal",
            "start": "2026-12-31",
            "until": "2027-01-01",
            "revoked": False,
            "evidence_sha256": sha256(PROOF),
        },
    }


@pytest.fixture(scope="module")
def pool():
    if not shutil.which("ffmpeg"):
        pytest.skip("requires FFmpeg CPU filters")
    task = plan(brief())
    takes = {}
    for route in ROUTES:
        wave, receipt = capture(task, route)
        takes[route] = intake(task, route, wave, PROOF, receipt, DAY)
    return task, takes


def vote(forms, preference, seats=(1, 2)):
    rows = []
    for i in seats:
        f = deepcopy(forms[i - 1])
        f["reviewer"] = f"review{i}"
        for r in f["scores"]:
            r.update(
                heard=True,
                errors=0,
                clarity=5 if r["id"] == preference else 4,
                natural=4,
            )
        rows.append(f)
    return rows


def test_frozen_subject():
    b = brief() | {"script": "CaF₂ 与矿浆。"}
    p = plan(b)
    b["script"] = "变更"
    assert p["brief"]["script"] != b["script"]
    assert p["subject"]["spoken"] == "氟化钙 与矿浆。"
    assert p["subject"]["window"] == [24000, 120000]
    assert p["orders"] == 0 and not p["submitted"] and p["reserve_fen"] == 400
    assert len({r["subject_sha256"] for r in p["routes"].values()}) == 1
    assert len({r["request"] for r in p["routes"].values()}) == 4
    api, local, m, j = [p["routes"][k] for k in ROUTES]
    assert (
        api["payload"]["input"]
        == m["payload"]["text"]
        == j["text"]
        == p["subject"]["spoken"]
    )
    assert local["argv"][-1] == "spoken.txt"
    assert len(local["requires"]) == 2 and j["mode"] == "import-only"


@pytest.mark.parametrize(
    "bad",
    [
        {"script": "OCR"},
        {"industry": "bank", "script": "T+1"},
        {"fps": 29},
        {"stop": 13},
        {"stop": 500},
        {"first": -1},
        {"use": "other"},
        {"options": {}},
        {"budget_fen": 399},
        {"budget_fen": True},
        {"script": " "},
    ],
)
def test_bad_plan(bad):
    with pytest.raises(ValueError):
        plan(brief() | bad)


@pytest.mark.parametrize(
    "route, key, val",
    [
        ("minimax", "cap_fen", -1),
        ("minimax", "model", "bad"),
        ("moss_api", "model", "e"),
        ("moss_api", "voice", "cloned"),
        ("moss_local", "model", "remote"),
        ("moss_local", "voice", "path"),
        ("jimeng", "model", "doubao"),
        ("jimeng", "voice", "../file"),
    ],
)
def test_no_guess(route, key, val):
    b = brief()
    b["options"][route][key] = val
    with pytest.raises(ValueError):
        plan(b)


def test_local_index(tmp_path):
    (tmp_path / "models" / "model").mkdir(parents=True)
    (tmp_path / "checks").mkdir()
    index = tmp_path / "checks/model.json"
    target = tmp_path / "models/model/shard.safetensors"
    target.write_bytes(b"abc")
    dump(index, {"revision": "r", "files": {"shard.safetensors": {"bytes": 3}}})
    assert not index_files(tmp_path, "model")["hash_verified"]
    target.write_bytes(b"ab")
    with pytest.raises(ValueError):
        index_files(tmp_path, "model")
    index.write_text('{"files":{"../../checks/model.json":{"bytes":0}}}')
    with pytest.raises(ValueError):
        index_files(tmp_path, "model")


def test_decoding():
    signal = ping()
    msg = {
        "base_resp": {"status_code": 0},
        "data": {"audio": signal.hex(), "status": 2},
    }
    assert minimax_audio(msg) == signal
    for update in (
        {"status": 1},
        {"audio": "https://invalid.test"},
        {"audio": "aa" * 60},
        {"audio": ""},
    ):
        with pytest.raises(ValueError):
            minimax_audio(msg | {"data": msg["data"] | update})
    with pytest.raises(ValueError):
        minimax_audio(msg | {"base_resp": {"status_code": 1001}})


@pytest.mark.parametrize(
    "key,value",
    [
        ("request", "stale"),
        ("fee_fen", 101),
        ("fee_fen", True),
        ("voice", "other"),
        ("transcript", "矿浆流过球模机。"),
        ("audio_sha256", "0" * 64),
        ("grant.site", "another"),
        ("grant.speaker", "different"),
        ("grant.use", "commercial"),
        ("grant.start", "2027-01-02"),
        ("grant.until", "2026-12-31"),
        ("grant.revoked", True),
        ("grant.evidence_sha256", "1" * 64),
    ],
)
def test_intake_blocks(key, value):
    p = plan(brief())
    wav, receipt = capture(p, "moss_api")
    if key.startswith("grant."):
        receipt["grant"][key[6:]] = value
    else:
        receipt[key] = value
    with pytest.raises(ValueError):
        intake(p, "moss_api", wav, PROOF, receipt, DAY)


@FF
def test_acoustic_flags():
    for bad in (
        ping(stereo=-1),
        wave_data(bytes(96000), 48000),
        wave_data(b"\xff\x7f" * 48000, 48000),
        wave_data(b"\x00\x08" * 48000, 48000),
        ping()[:-99],
        b"wrong header",
        ping(amplitude=15000)[:300],
    ):
        with pytest.raises(ValueError):
            standardize(bad, 96000)
    with pytest.raises(ValueError, match="超出"):
        standardize(ping(), 24000)
    raw = bytearray(unpack(ping(amplitude=420))[2])
    raw[18000:18002] = b"\xf0\x7f"
    with pytest.raises(ValueError, match="峰值"):
        standardize(wave_data(raw, 48000), 96000)


@FF
def test_level_and_resample():
    out, m = standardize(ping(hz=24000, stereo=1), 96000)
    rate, ch, pcm = unpack(out)
    assert (rate, ch) == (48000, 1)
    assert m["native_channels"] == 2 and m["native_rate"] == 24000
    assert abs(m["after"]["lufs"] + 23) < 0.5 and m["after"]["dbtp"] <= -1.5
    assert m["trim_48k"] == [3360, 54240]
    assert pcm[:2] == pcm[-2:] == bytes(2)
    assert m["remaining_samples"] + len(pcm) // 2 == 96000


@pytest.mark.parametrize("route", ROUTES)
def test_each_provider_can_win(pool, route):
    task, takes = pool
    private, forms, audio = jury(task, takes, MAP)
    assert private["state"] == "hold" and private["fees_fen"] == 170
    assert list(audio) == ["A.wav", "B.wav", "C.wav", "D.wav"]
    doc = html(task["subject"], forms).decode()
    assert doc.count("</script>") == 1 and "&lt;/script&gt;" in doc
    assert not any(
        secret in doc for secret in (*ROUTES, "internal-demo", "engineer", "fee_fen")
    )
    assert {f["scores"][0]["id"] for f in forms} == set("ABCD")
    result, _, _ = jury(task, takes, MAP, vote(forms, MAP[route]))
    assert result["winner"] == route and not result["signed_off"]


def test_stalemate(pool):
    task, takes = pool
    _, forms, _ = jury(task, takes, MAP)
    for row in (vote(forms, "A", (1,)), vote(forms, "A", (1, 3)), vote(forms, None)):
        assert jury(task, takes, MAP, row)[0]["winner"] is None
    row = vote(forms, "A")
    row[0]["scores"][0]["errors"] = 1
    assert jury(task, takes, MAP, row)[0]["winner"] is None
    assert jury(task, takes, MAP, vote(forms, "B", (3, 4)))[0]["winner"] == "moss_local"
    assert (
        jury(task, takes, MAP, vote(forms, "B", (1, 2, 3, 4)))[0]["winner"]
        == "moss_local"
    )


def test_invalid_votes(pool):
    p, takes = pool
    _, forms, _ = jury(p, takes, MAP)
    for bad in (
        {"reviewer": "OWNER"},
        {"reviewer": "actor3"},
        {"reviewer": "engineer"},
        {"seat": 2},
        {"reviewer": "Review2"},
        {"revision": "x"},
        {"scores": []},
    ):
        rows = vote(forms, "B")
        rows[0].update(bad)
        with pytest.raises(ValueError):
            jury(p, takes, MAP, rows)
    for bad in (
        {"heard": False},
        {"heard": 1},
        {"id": "D"},
        {"audio_sha256": "x"},
        {"natural": 0},
        {"errors": -1},
    ):
        rows = vote(forms, "B")
        rows[0]["scores"][0].update(bad)
        with pytest.raises(ValueError):
            jury(p, takes, MAP, rows)
    for k, v in (("wave", takes["moss_local"]["wave"]), ("request", "x")):
        with pytest.raises(ValueError):
            jury(p, takes | {"moss_api": takes["moss_api"] | {k: v}}, MAP)


def test_splice_and_repair(pool):
    task, takes = pool
    voice = base64.b64decode(takes["jimeng"]["wave"])
    window = task["subject"]["window"]
    for ch in (1, 2):
        raw = bytearray(bytes(3 * 48000 * 2 * ch))
        raw[96000 * ch : 96020 * ch] = b"\x44\x77" * 10 * ch
        master = make_wav(raw, channels=ch)
        edited, undo, rec = splice(master, sha256(master), window, voice)
        a, b = [44 + 2 * ch * x for x in window]
        assert (
            edited[:a] == master[:a] and edited[b:] == master[b:] and edited != master
        )
        assert rollback(edited, undo, rec) == master
        with pytest.raises(ValueError):
            rollback(edited, undo + b"x", rec)
        with pytest.raises(ValueError):
            rollback(edited[:-1], undo, rec)
        with pytest.raises(ValueError):
            splice(master, "0" * 64, window, voice)
        raw[2 * ch * window[0] - 2 : 2 * ch * window[0]] = b"\x44\x77"
        loud = make_wav(raw, channels=ch)
        with pytest.raises(ValueError, match="触及"):
            splice(loud, sha256(loud), window, voice)


def test_no_overwrite_and_draft(tmp_path):
    p = plan(brief())
    d = tmp_path / "in"
    request(p, d)
    with pytest.raises(FileExistsError):
        request(p, d)
    state = prepare(d, tmp_path / "out", DAY)
    assert set(state["pending"]) == set(ROUTES) and state["winner"] is None
    assert not (tmp_path / "out/listen").exists()
    with pytest.raises(FileExistsError):
        dump(d / "plan.json", {})
    (d / "spoken.txt").write_text("变更")
    with pytest.raises(ValueError):
        prepare(d, tmp_path / "another", DAY)
    (d / "duplicate.json").write_text('{"a":1,"a":2}')
    with pytest.raises(ValueError):
        load(d / "duplicate.json")
    (d / "link").symlink_to(d / "plan.json")
    with pytest.raises(ValueError):
        load(d / "link")


@FF
def test_end_to_end(tmp_path):
    p = plan(brief())
    src, session, dest = tuple(tmp_path / k for k in ("in", "session", "preview"))
    master = tmp_path / "master.wav"
    dump(master, MASTER)
    request(p, src)
    for r in ROUTES:
        raw, receipt = capture(p, r)
        dump(src / (r + ".grant"), PROOF)
        dump(src / (r + ".wav"), raw)
        (src / (r + ".json")).write_text(json.dumps(receipt))
    state = prepare(src, session, DAY)
    assert not state["pending"] and state["winner"] is None
    forms = [load(session / f"listen/seat-{i}.json") for i in (1, 2)]
    paths = []
    for v in vote(forms, "C"):
        dest_vote = tmp_path / f"vote-{v['seat']}.json"
        dump(dest_vote, v)
        paths.append(dest_vote)
    chosen = decide(src, session, paths, dest, DAY, master)
    assert chosen["winner"] and not chosen["commercial_clearance"]
    restored = rollback(
        (dest / "preview.wav").read_bytes(),
        (dest / "undo.pcm").read_bytes(),
        load(dest / "edit.json"),
    )
    assert restored == MASTER == master.read_bytes()
    (session / "listen/C.wav").write_bytes(b"x")
    with pytest.raises(ValueError, match="匿名副本"):
        decide(src, session, paths, tmp_path / "altered", DAY)
    with pytest.raises(ValueError, match="原件缺失"):
        decide(src, session, paths, tmp_path / "expired", date(2027, 1, 2))


def test_private_abridgement(tmp_path):
    import re

    from frametrace.cg_cast_archive import review_cue
    from frametrace.cg_sound import manifest, subtitles

    clip = tmp_path / "final"
    clip.mkdir()
    stems = ["narration", "plant"]
    for i, k in enumerate(stems + ["mix"]):
        dump(clip / (k + ".wav"), ping(i))
    dump(clip / "edit.json", {})
    srt = subtitles([(1, 23)], ["球磨机。"]).encode()
    dump(clip / "narration.srt", srt)
    dump(clip / "narration.vtt", b"test")
    dump(tmp_path / "check-final.json", {"manifest": manifest(clip, stems)})
    dump(
        tmp_path / "final-asr.json",
        {
            "cues": [{"id": 1, "transcript": "球模机"}],
            "srt": sha256(srt),
            "audio": sha256(ping(2)),
        },
    )
    page, check = review_cue(tmp_path, 1)
    assert check["samples"] == [2000, 46000] and not check["signed_off"]
    excerpts = re.findall(rb'base64,([^"]+)', page)
    for i, data in zip((0, 2), excerpts, strict=True):
        assert unpack(base64.b64decode(data))[2] == unpack(ping(i))[2][4000:92000]
    with pytest.raises(ValueError):
        review_cue(tmp_path, 2)
    (clip / "narration.wav").write_bytes(ping(4))
    with pytest.raises(ValueError):
        review_cue(tmp_path, 1)


@pytest.mark.parametrize(
    "rate", ["30000/1001", "60000/1001", "24000/1001", "29/1", "120000/1001"]
)
def test_fractional_windows(rate):
    n, d = map(int, rate.split("/"))
    step = n // d
    last = 0
    # Ten minutes of contiguous segments. A rounded samples/frame accumulator
    # would drift by thousands of samples before the final boundary.
    for start in range(0, 600 * n // d - step, step):
        window = frame_window(rate, start, start + step)
        assert window[0] == last
        last = window[1]
        assert 2 * abs(last * n - (start + step) * 48000 * d) <= n
    task = plan(brief() | {"fps": rate, "first": step, "stop": 3 * step})
    assert task["subject"]["window"] == frame_window(rate, step, 3 * step)
    assert task["orders"] == 0 and task == plan(task["brief"])


@pytest.mark.parametrize(
    "fps",
    [
        0,
        True,
        29.97,
        "29.97",
        "30000/0",
        "30000/1000.0",
        "121/1",
        "1/2",
        " 30000/1001",
        "3" * 512 + "/1001",
    ],
)
def test_bad_timebase(fps):
    with pytest.raises(ValueError):
        plan(brief() | {"fps": fps})


def test_fractional_splice(pool):
    _, takes = pool
    voice = base64.b64decode(takes["jimeng"]["wave"])
    edge = frame_window("30000/1001", 16, 76)
    assert edge == [25626, 121722]
    edited, undo, record = splice(MASTER, sha256(MASTER), edge, voice)
    _, _, pcm = unpack(edited)
    assert pcm[: 2 * edge[0]] == bytes(edge[0] * 2)
    assert pcm[2 * edge[0] : 2 * edge[0] + len(voice) - 44] == unpack(voice)[2]
    assert pcm[2 * edge[1] :] == unpack(MASTER)[2][2 * edge[1] :]
    assert rollback(edited, undo, record) == MASTER


def promote(wav, width):
    hz, ch, raw = unpack(wav)
    data = bytearray(len(raw) // 2 * width)
    data[width - 2 :: width] = raw[::2]
    data[width - 1 :: width] = raw[1::2]
    file = io.BytesIO()
    with wave.open(file, "wb") as f:
        f.setparams((ch, width, hz, 0, "NONE", ""))
        f.writeframes(data)
    return file.getvalue()


@FF
@pytest.mark.parametrize("width", [3, 4])
def test_wide_intake(width):
    task = plan(brief())
    original, receipt = capture(task, "jimeng")
    wide = promote(original, width)
    receipt["audio_sha256"] = sha256(wide)
    take = intake(task, "jimeng", wide, PROOF, receipt, DAY)
    metrics = take["metrics"]
    assert metrics["native_bits"] == width * 8 and metrics["input_sha256"] == sha256(
        wide
    )
    assert base64.b64decode(take["wave"]) == standardize(original, 96000)[0]
    with pytest.raises(ValueError, match="原始 WAV"):
        intake(task, "jimeng", original, PROOF, receipt, DAY)
    with pytest.raises(ValueError, match="PCM16"):
        unpack(wide, stem=True)
    converted, stats = standardize(promote(ping(hz=96000, stereo=1), width), 96000)
    assert unpack(converted)[:2] == (48000, 1)
    assert stats["native_channels"] == 2 and stats["native_rate"] == 96000
    with pytest.raises(ValueError, match="相消"):
        standardize(promote(ping(stereo=-1), width), 96000)


@pytest.mark.parametrize("width", [3, 4])
def test_bad_wide_audio(width):
    wav = promote(ping(), width)
    for rail in (-(1 << (width * 8 - 1)), (1 << (width * 8 - 1)) - 1):
        sample = rail.to_bytes(width, "little", signed=True)
        with pytest.raises(ValueError, match="源样点削顶"):
            standardize(wav[:44] + sample + wav[44 + width :], 96000)
    malformed = bytearray(wav)
    malformed[34] = width * 8 - 1
    with pytest.raises(ValueError, match="位深"):
        standardize(bytes(malformed), 96000)
    malformed = bytearray(wav)
    malformed[40:44] = (len(wav) - 45).to_bytes(4, "little")
    with pytest.raises(ValueError, match="未对齐"):
        standardize(bytes(malformed), 96000)
    malformed = bytearray(wav)
    malformed[20] = 3
    with pytest.raises(ValueError):
        standardize(bytes(malformed), 96000)


def test_similarity_shift_and_padding():
    # Sweep avoids periodic alignment ambiguities and exercises both lag signs.
    signal = array(
        "h", (int(7000 * math.sin(i * 0.02 + i * i / 2400000)) for i in range(48000))
    )
    source = make_wav(signal.tobytes())
    altered = array("h", (-i // 2 for i in signal))
    delayed = make_wav(bytes(2 * 1179) + altered.tobytes() + bytes(2 * 16000))
    for x, y, lag in [(source, delayed, 1179), (delayed, source, -1179)]:
        row = screen({"A": x, "B": y})["pairs"][0]
        assert row["near"] and row["inverted"] and row["lag_samples"] == lag
    # Overlap alone is insufficient if a second sentence was appended.
    longer = make_wav(signal.tobytes() * 2)
    assert not screen({"A": source, "B": longer})["pairs"][0]["near"]
    with pytest.raises(ValueError, match="静音"):
        screen({"A": source, "B": make_wav(bytes(96000))})


def test_similarity_coordinator_only(pool):
    p, takes = pool
    private, forms, _ = jury(p, takes, MAP)
    assert len(private["similarity"]["pairs"]) == 6
    assert not any(pair["near"] for pair in private["similarity"]["pairs"])
    assert "similarity" not in json.dumps(forms)
    assert "abs_correlation" not in html(p["subject"], forms).decode()


@FF
def test_reencoded_copy_blocks_ballots(tmp_path):
    encoder = subprocess.run(
        ["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, check=True
    )
    if b"libmp3lame" not in encoder.stdout:
        pytest.skip("requires libmp3lame for the re-encoding control")

    def ff(data, *options):
        return subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-loglevel",
                "error",
                "-filter_threads",
                "1",
                "-threads",
                "1",
                "-i",
                "pipe:0",
                "-threads",
                "1",
                *options,
                "pipe:1",
            ],
            input=data,
            capture_output=True,
            check=True,
            timeout=10,
        ).stdout

    p = plan(brief())
    src, dest = tmp_path / "in", tmp_path / "out"
    request(p, src)
    for route in ROUTES:
        wav, receipt = capture(p, route)
        if route == "jimeng":
            mp3 = ff(
                ping(0),
                "-af",
                "volume=-4dB,adelay=23",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "96k",
                "-f",
                "mp3",
            )
            wav = make_wav(ff(mp3, "-f", "s16le"))
            receipt["audio_sha256"] = sha256(wav)
        dump(src / (route + ".grant"), PROOF)
        dump(src / (route + ".wav"), wav)
        (src / (route + ".json")).write_text(json.dumps(receipt))
    state = prepare(src, dest, DAY)
    assert state["ready"] == sorted(ROUTES) and state["orders"] == 0
    assert "近重复" in state["pending"]["trial"]
    assert (
        "moss_api" in state["pending"]["trial"]
        and "jimeng" in state["pending"]["trial"]
    )
    assert not (dest / "listen").exists() and not (dest / "coordinator.json").exists()
