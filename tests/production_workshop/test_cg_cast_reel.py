"""Transport fixtures only. Never treated as human listening or commercial signoff."""

from datetime import date

import pytest

from frametrace.advisor.cases_core import digest
from frametrace.cg_cast import API_MODEL, ROUTES
from frametrace.cg_cast_audio import unpack
from frametrace.cg_cast_reel import page, review_notes
from frametrace.cg_sound import manifest, subtitles
from frametrace.power_review.common import sha256, wave_data
from tools.cg_cast import dump, load
from tools.cg_cast_reel import audit, build, slice_wav, take_for

DAY = date(2027, 1, 1)


def fixture(root):
    mix = root / "final"
    mix.mkdir()
    pool = root / "take-A"
    pool.mkdir()
    src = b"\x01\x00" * 48000 * 60
    dry = wave_data(src, 48000)
    wet = wave_data(b"\x02\x00" * 48000 * 60, 48000)
    for name, raw in [("narration", dry), ("mix", wet), ("plant", dry)]:
        dump(mix / f"{name}.wav", raw)
    takes = []
    cues = []
    observed = []
    for n in range(1, 13):
        first = n * 50
        fragment = wave_data(src[:96000], 48000)
        take = {
            "id": n,
            "sha256": sha256(fragment),
            "start_frame": first,
            "end_frame": first + 24,
            "voice": "demo",
        }
        dump(pool / f"{n:03}.wav", fragment)
        dump(
            pool / f"{n:03}.json",
            {
                **take,
                "distribution": "unreviewed",
                "text": "球磨机。",
                "pinyin": "qiu2 mo2 ji1",
            },
        )
        takes.append(take)
        cues.append((first, first + 24))
        observed.append({"id": n, "transcript": "球模机" if n == 11 else "球磨机"})
    srt = subtitles(cues, ["球磨机。"] * 12).encode()
    dump(mix / "edit.json", {"fps": 24, "rate": 48000, "takes": takes})
    dump(mix / "narration.srt", srt)
    dump(mix / "narration.vtt", b"test")
    dump(root / "check-final.json", {"manifest": manifest(mix, ["narration", "plant"])})
    dump(
        root / "final-asr.json",
        {"audio": sha256(wet), "srt": sha256(srt), "cues": observed},
    )
    return {
        "fps": 24,
        "site": "internal-demo",
        "use": "internal",
        "industry": "mining",
        "direction": "普通话",
        "budget_fen": 0,
        "overrides": [],
        "stem_sha256": sha256(dry),
        "options": {
            route: {"voice": voice, "model": model, "cap_fen": 0}
            for route, voice, model in zip(
                ROUTES,
                ("default", "default", "dry", "unassigned"),
                (API_MODEL, "bf16", "speech-2.8-hd", "manual"),
                strict=True,
            )
        },
    }


def test_batch(tmp_path):
    template = fixture(tmp_path)
    target = tmp_path / "reel"
    for invalid in [
        {"fps": 30},
        {"use": "commercial"},
        {"stem_sha256": "f" * 64},
        {"budget_fen": 2},
    ]:
        with pytest.raises(ValueError):
            build(tmp_path, {**template, **invalid}, target)
    ref = build(tmp_path, template, target)
    with pytest.raises(FileExistsError):
        build(tmp_path, template, target)
    result = audit(target, DAY, ref)
    assert not result["ready"] and not result["signed_off"] and result["winner"] is None
    assert result["eligible"] == dict.fromkeys(ROUTES, 0)
    assert result["metrics"]["原片转写待核"] == [11]
    assert len(list(target.glob("*/*.json"))) == 60
    assert (
        len(
            {
                load(src)["routes"]["minimax"]["request"]
                for src in target.glob("*/plan.json")
            }
        )
        == 12
    )
    with pytest.raises(ValueError):
        audit(target, DAY, "f" * 64)
    for filename in [
        "11-mix.wav",
        "index.html",
        "05/plan.json",
        "reel.json",
        "03/spoken.txt",
    ]:
        path = target / filename
        initial = path.read_bytes()
        path.write_bytes(initial + b"X")
        with pytest.raises(ValueError):
            audit(target, DAY, ref)
        path.write_bytes(initial)
    take = load(tmp_path / "final/edit.json")["takes"][10]
    (tmp_path / "take-A/011.wav").write_bytes(b"invalid")
    with pytest.raises(ValueError):
        take_for(tmp_path, take, "球磨机。")


def test_pcm_keep_stereo():
    raw = bytes(range(256)) * 45000
    assert unpack(slice_wav((48000, 2, raw), 1, 20)) == (48000, 2, raw[4:80])
    for a, b in [(-1, 4), (3, 2), (4, 2880001)]:
        with pytest.raises(ValueError):
            slice_wav((48000, 2, raw), a, b)


def test_notes():
    reel = {"rows": [{"id": 1, "text": "球磨机。"}, {"id": 2, "text": "</script>"}]}
    vote = {"id": 1, "heard": "球模机", "decision": "仍有疑问", "note": "核对术语"}

    def test(rows):
        return review_notes(reel, {"batch": digest(reel), "notes": rows})

    result = test([vote])
    assert result["untouched"] == [2] and result["follow_up"] == [1]
    assert not result["signed_off"] and result["winner"] is None
    assert page(reel).count(b"</script>") == 1
    for invalid in [
        [],
        [vote, vote],
        [dict(vote, id=True)],
        [dict(vote, id=3)],
        [dict(vote, note="")],
        [dict(vote, heard="")],
        [dict(vote, decision="胜出")],
    ]:
        with pytest.raises(ValueError):
            test(invalid)
    with pytest.raises(ValueError):
        review_notes(reel, {"batch": "f" * 64, "notes": [vote]})


def test_level_hotspot():
    from tools.cg_cast_reel import compare_levels

    section = b"\x10\x00" * 4800
    silence = bytes(9600)
    clip = (48000, 1, section + section + silence)
    mix = (48000, 1, section + b"\x18\x00" * 4800 + section)
    assert compare_levels(clip, mix, 1500) == {
        "active_100ms": 2,
        "lowest_db": 6.02,
        "at_sample": 6300,
    }
    assert compare_levels(clip, clip, 0)["lowest_db"] is None
    with pytest.raises(ValueError):
        compare_levels((48000, 1, silence), (48000, 1, silence), 0)
    with pytest.raises(ValueError):
        compare_levels((48000, 2, silence), (48000, 1, silence), 0)
