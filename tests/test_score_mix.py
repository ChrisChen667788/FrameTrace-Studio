"""Sample-level checks with non-musical, seeded broadband test noise."""

import base64
import io
import json
import random
import shutil
import wave

import pytest

from frametrace.film_next import examples, run
from frametrace.power_review.common import sha256, wave_data
from frametrace.score.mix import inspect_music, mix

ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="requires local FFmpeg")


def wav(pcm, channels=2, width=3, rate=48000):
    out = io.BytesIO()
    with wave.open(out, "wb") as writer:
        writer.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        writer.writeframes(pcm)
    return out.getvalue()


def pack(value):
    return value.to_bytes(3, "little", signed=True)


@pytest.fixture(scope="module")
def signal():
    rng = random.Random(42)
    # Stereo difference is always +/- 1,600,000, independent of mono dialogue.
    noise = b"".join(pack(v) + pack(-v) for v in rng.choices((-800000, 800000), k=4800))
    voice = b"".join(
        rng.randint(-7000, 7000).to_bytes(2, "little", signed=True) for _ in range(1600)
    )
    return wave_data(voice * 100, 16000), wav(noise * 100)


def task(voice, music):
    record = examples()[60]
    record["spec"]["seconds"] = 10
    record["dialogue"] = {
        "sha256": sha256(voice),
        "wav": base64.b64encode(voice).decode(),
        "ranges": [[24, 48], [48, 72], [73, 240]],
    }
    record["music"] = {
        "origin": "local",
        "sha256": sha256(music),
        "bpm": 120,
        "offset_frame": 0,
        "duck_db": 12,
        "grant": {
            "holder": "fixture",
            "sha256": sha256(music),
            "film": True,
            "track": True,
            "stems": False,
        },
    }
    return record


@ffmpeg
def test_review_to_preview_sample_accurate_ducking(signal):
    voice, music = signal
    result = run(60, task(voice, music))
    assert not result["issues"]
    plan = result["plan"]
    preview, meter = mix(voice, music, plan)
    json.dumps(meter, allow_nan=False)
    assert meter["sha256"] == sha256(preview)
    assert meter["music_sha256"] == sha256(music) == plan["music"]["source"]
    assert meter["dialogue_sha256"] == sha256(voice) == plan["dialogue"]
    assert meter["grant_digest"] == plan["music"]["grant_digest"]
    assert meter["music_reviewed"] is False
    assert -60 < meter["lufs"] < 0
    assert meter["sample_peak_db"] < 0 and meter["dbtp"] <= -1
    assert meter["gain_db"] == [[24, -12], [72, 0], [73, -12], [240, 0]]
    with wave.open(io.BytesIO(preview)) as reader:
        assert reader.getparams()[:4] == (2, 3, 48000, 480000)
        audio = reader.readframes(480000)

    def channel(index, ch):
        offset = 6 * index + 3 * ch
        return int.from_bytes(audio[offset : offset + 3], "little", signed=True)

    def bed(index):
        return abs(channel(index, 0) - channel(index, 1)) / 1600000

    full = 10 ** ((meter["master_trim_db"] + meter["music_gain_db"]) / 20)
    ducked = full * 10 ** (-12 / 20)
    assert bed(0) == pytest.approx(full, abs=2e-6)
    assert bed(48000 - 480) > bed(48000 - 240) > bed(48000) > 0
    for i in (48000, 95999, 96000, 143999, 146000, 479999):
        assert bed(i) == pytest.approx(ducked, abs=2e-6)
    assert bed(144000) < bed(144480) < bed(144960)
    assert bed(145000) == pytest.approx(full, abs=2e-6)
    # Adding the channels cancels the test bed, retaining the voice through ducking.
    assert max(abs(channel(i, 0) + channel(i, 1)) for i in range(48000, 49800)) > 100000


def test_unauthorized_or_stale_plan(signal):
    voice, music = signal
    record = task(voice, music)
    plan = run(60, record)["plan"]
    record["music"]["grant"]["film"] = False
    denied = run(60, record)
    assert denied["issues"]
    with pytest.raises(ValueError, match="授权"):
        mix(voice, music, denied["plan"])
    with pytest.raises(ValueError, match="对白"):
        mix(voice[:-1], music, plan)
    with pytest.raises(ValueError, match="配乐"):
        mix(voice, music[:-1], plan)
    for invalid in (
        {"origin": "api-receipt"},
        {"grant_digest": ""},
        {"gain_db": [[0, -5]]},
        {"gain_db": [[10, 3], [30, 0]]},
        {"gain_db": [[12, -3], [10, 0]]},
        {"gain_db": [[0, -10], [1, 0], [1, -3], [25, 0]]},
    ):
        with pytest.raises(ValueError):
            mix(voice, music, {**plan, "music": {**plan["music"], **invalid}})
    for invalid in ({"fps": 30}, {"frames": True}, {"frames": 241}):
        with pytest.raises(ValueError):
            mix(voice, music, {**plan, **invalid})


def test_wrong_audio_format_or_duration(signal):
    voice, music = signal
    for malformed in (
        voice,
        music[:-1],
        music + b"data",
        wav(music[44:], rate=44100),
        wav(music[44:], width=2),
        wav(music[44:], channels=1),
        wav(music[44:-6]),
        music[:34] + b"\x17" + music[35:],
    ):
        with pytest.raises(ValueError):
            inspect_music(malformed, 10)
    for invalid in (True, 9, 10.0, 11, 181):
        with pytest.raises(ValueError):
            inspect_music(music, invalid)


@ffmpeg
def test_silence_and_peak_risks(signal):
    voice, music = signal
    for sample in (wav(bytes(480000 * 6)), wav((pack(0) + pack(100000)) * 480000)):
        with pytest.raises(ValueError, match="静音"):
            inspect_music(sample, 10)
    with pytest.raises(ValueError, match="削波"):
        inspect_music(music[:44] + pack(8388607) + music[47:], 10)
    muted = voice[: 44 + 32000] + bytes(64000) + voice[44 + 96000 :]
    with pytest.raises(ValueError, match="对白区间"):
        mix(muted, music, run(60, task(muted, music))["plan"])


def test_missing_ffmpeg_fails_closed(monkeypatch, signal):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ValueError, match="FFmpeg"):
        inspect_music(signal[1], 10)


@ffmpeg
def test_coincident_peaks_trimmed_with_nonintegral_samples_per_frame(signal):
    # Two independent test impulses overlap after the dialogue is resampled.
    rng = random.Random(17)
    raw = bytearray(
        b"".join(
            rng.randint(-4600, 4600).to_bytes(2, "little", signed=True)
            for _ in range(2205)
        )
        * 100
    )
    raw[44100 - 200 : 44100 + 202] = (
        bytes(200) + (30100).to_bytes(2, "little") + bytes(200)
    )
    voice = wave_data(raw, 22050)
    pos = 44 + 48000 * 6
    source = signal[1]
    music = (
        source[: pos - 600]
        + bytes(600)
        + pack(7700000) * 2
        + bytes(600)
        + source[pos + 606 :]
    )
    record = task(voice, music)
    record["dialogue"]["ranges"] = []
    plan = run(60, record)["plan"]
    _, measurement = mix(voice, music, plan)
    assert measurement["gain_db"] == []
    assert measurement["master_trim_db"] < 0
    assert measurement["dbtp"] <= -1
    assert measurement["samples"] == 480000


@ffmpeg
def test_intersample_overload_even_if_no_sample_is_full_scale():
    rng = random.Random(21)
    # All samples below -1.5 dBFS; reconstructed peaks still exceed full scale.
    noise = b"".join(pack(rng.randint(-7000000, 7000000)) for _ in range(9600))
    with pytest.raises(ValueError, match="真峰过载"):
        inspect_music(wav(noise * 100), 10)
