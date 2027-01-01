import shutil
from copy import deepcopy

import pytest

from frametrace import cg_playback as pb


def clock():
    video = {
        "codec_type": "video",
        "codec_name": "h264",
        "index": 0,
        "time_base": "1/1000",
        "start_pts": 0,
        "duration_ts": 120,
        "nb_frames": "3",
        "r_frame_rate": "25/1",
        "width": 1920,
        "height": 1080,
    }
    audio = {
        **video,
        "codec_type": "audio",
        "codec_name": "aac",
        "index": 1,
        "nb_frames": "4",
    }
    packets = [
        {"stream_index": i, "pts": k, "duration": 40}
        for i in (0, 1)
        for k in ((0, 80, 40) if i == 0 else (-40, 0, 40, 80))
    ]
    return {"streams": [video, audio], "packets": packets}


def test_packet_clock_accounts_for_priming_and_reordered_pictures():
    stats = pb.packet_clock(clock())
    assert stats["frames"] == 3 and stats["max_edge_drift_frames"] == 0
    assert pb.distribution(range(1, 21))["p95_ms"] == 19


@pytest.mark.parametrize("kind", ["hole", "late", "missing", "vfr", "overlap"])
def test_bad_clock(kind):
    m = clock()
    if kind == "hole":
        m["packets"][-2]["pts"] += 1
    if kind == "late":
        m["streams"][1]["duration_ts"] += 1
    if kind == "missing":
        m["packets"].pop()
    if kind == "vfr":
        m["streams"][0]["r_frame_rate"] = "26/1"
    if kind == "overlap":
        m["packets"][-2]["duration"] += 1
    with pytest.raises(ValueError):
        pb.packet_clock(m)


def test_mask_limits_and_continuity():
    np = pytest.importorskip("numpy")
    report = {
        "policy": {"window_ms": 100, "min_margin_db": 8},
        "risks": [{"ms": 100, "margin_db": -20}],
    }
    curve = pb.attenuation(24017, report, 12)
    assert len(curve) == 24017 and curve[0] == curve[-1] == 1
    assert np.max(abs(np.diff(curve))) < 0.001
    assert np.allclose(curve[4800:9600], 10 ** (-0.6))
    with pytest.raises(ValueError):
        pb.attenuation(48000, report, True)


def test_rollback_and_mixed_revision(tmp_path):
    np = pytest.importorskip("numpy")
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg")
    from frametrace.cg_sound_mix import write_pcm

    rng = np.random.default_rng(8)
    voice = rng.normal(0, 0.04, (96000, 2)).astype(np.float32)
    bed = rng.normal(0, 0.05, voice.shape).astype(np.float32)
    for name, x in (("narration", voice), ("plant", bed), ("mix", voice + bed)):
        write_pcm(tmp_path / (name + ".wav"), x)
    policy = {
        "lufs": -19,
        "tolerance_lu": 1,
        "true_peak_db": -1.5,
        "min_margin_db": 8,
        "speech_gate_db": -42,
        "window_ms": 100,
        "background": ["plant"],
    }
    original = deepcopy(policy)
    out = tmp_path / "new"
    out.mkdir()
    d = pb.preview(tmp_path, policy, out, 12)
    assert len(d["before"]["risks"]) == 20
    assert not d["after"]["risks"] and not d["signed_off"] and original == policy
    assert pb.mix_check(tmp_path, policy) == d["before"]
    (tmp_path / "plant.wav").write_bytes((tmp_path / "narration.wav").read_bytes())
    with pytest.raises(ValueError, match="重建"):
        pb.preview(tmp_path, policy, tmp_path / "bad", 12)
    with pytest.raises(ValueError):
        pb.mix_check(tmp_path, {**policy, "background": ["plant", "plant"]})
