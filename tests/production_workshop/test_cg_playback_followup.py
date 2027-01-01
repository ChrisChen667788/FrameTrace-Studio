"""Cross-review regressions for real playback, audio tails and immutable source packs."""

import json
from copy import deepcopy

import pytest

from frametrace import cg_playback_stage as pb
from frametrace import cg_playback_stage_media as media
from frametrace.cg_edit_next import signature
from frametrace.power_review.common import wave_data
from tools import cg_playback_stage as tool

from .test_cg_playback_stage import H, N, W, film, ops, player_at, rgb, voice


def test_player_keeps_new_revision_for_play_export_and_next_drag(tmp_path):
    player = player_at(tmp_path)
    p = film()
    with player.store:
        old = player.index
        player.drag(**ops(p))
        assert player.show(8) == rgb(10)
        q = player.commit(p)
        assert player.show(8) == player.show(8, True) == rgb(10)
        assert next(media.timeline_pixels(player, 8, 9)) == rgb(10)
        assert player.index.revision == signature(q) != old.revision
        player.drag(**ops(q))
        assert player.show(8) == rgb(12)
        player.cancel()
        assert player.show(8) == rgb(10)


def test_plan_rejects_non_slip_including_unchanged_pixels():
    p = film()
    for changes in (
        {"speed": "1/2"},
        {"label": "other"},
        {"group": "hidden"},
        {"src": "1/2"},
    ):
        q = deepcopy(p)
        q["clips"][0].update(changes)
        with pytest.raises(ValueError):
            media.plan(p, q)
    with pytest.raises(ValueError):
        media.plan(p, dict(p, locks=["V1"]))
    locked = dict(p, locks=["V1"])
    q = deepcopy(locked)
    q["clips"][0]["src"] = 1
    with pytest.raises(ValueError):
        media.plan(locked, q)


def test_backward_reconstruction_and_explicit_recipe_must_reach_same_cut():
    p = film()
    p["clips"][0].update(speed="-1/2", src=10)
    q = deepcopy(p)
    q["clips"][0]["src"] = "9"
    assert media.replay(p, q) == ops(p)["operations"]
    assert media.plan(p, q, recipe=ops(p)) == media.plan(p, q)
    wrong = ops(p)
    wrong["operations"][0]["delta"] = 1
    with pytest.raises(ValueError):
        media.plan(p, q, recipe=wrong)
    wrong["operations"][0]["op"] = "slide"
    with pytest.raises(ValueError):
        media.plan(p, q, recipe=wrong)


def test_aac_does_not_hide_short_or_long_audio(tmp_path):
    a = player_at(tmp_path)
    with a.store:
        for length in (4800, 48000, 60000):
            wav = tmp_path / f"{length}.wav"
            path = tmp_path / f"{length}.mp4"
            wav.write_bytes(wave_data(voice()[:2] * length, 48000))
            media.encode(a, 0, N, wav, path, web=True)
            if length == 48000:
                assert media.check_reel(path, W, H, 24, N, web=True) == length
            else:
                with pytest.raises(ValueError, match="样点"):
                    media.check_reel(path, W, H, 24, N, web=True)


def test_bench_nested_output_never_creates_file(tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "checked_volume", lambda: tmp_path)
    folder = tmp_path / "projects" / "pack"
    folder.mkdir(parents=True)
    tool.write(folder / "playback.json", {"signed_off": False})
    pin = tool.receipt(folder)
    out = folder / "child"
    with pytest.raises(ValueError, match="基准输出"):
        tool.main(["bench", str(folder), pin, str(out)])
    assert not out.exists() and tool.open_checked(folder, pin) == {"signed_off": False}


def test_rebind_exported_ffv1_as_source(tmp_path):
    a = player_at(tmp_path)
    with a.store:
        info = media.segment(a, voice(), 0, N, tmp_path)
    take = tmp_path / info["file"]
    log = tmp_path / "frames.json"
    log.write_text(json.dumps(list(range(N))))
    p = film()
    p["assets"]["camera"]["sha256"] = pb.file_hash(log)
    ref = pb.binding(p, log, take, info["sha256"])
    assert ref["frames"] == 24 and ref["stream"]["codec_name"] == "ffv1"
    assert list(pb.decode(take, W, H, N)) == list(map(rgb, range(N)))


def test_mkv_does_not_allow_bad_packet_durations_or_drift():
    rows = [{"pts": x, "duration": 41} for x in (0, 42, 83, 125)]
    pb.timestamps(rows, "1/1000", 24, 4, True, require_duration=True)
    for corrupt in (
        {"pts": 84},
        {"pts": 83, "duration": 40},
        {"pts": 83, "duration": 43},
        {"pts": 83, "duration": None},
    ):
        invalid = deepcopy(rows)
        invalid[2].update(corrupt)
        with pytest.raises(ValueError):
            pb.timestamps(invalid, "1/1000", 24, 4, True, require_duration=True)
