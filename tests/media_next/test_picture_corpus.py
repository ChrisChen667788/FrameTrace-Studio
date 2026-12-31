"""Reproducible #68 fixtures. No projects, external providers or display required."""

import json
import shutil

import pytest
from PIL import ImageChops

from tools.picture_review_corpus import build, digest, render
from tools.picture_review_score import differences, read_lines, replay


def test_68_oracle_counts_wrong_type_and_positions_in_both_directions():
    result = differences(
        {"black": [3, 4], "freeze": [5]},
        [
            {"frame": 3, "issues": ["freeze"]},
            {"frame": 4, "issues": ["black"]},
            {"frame": 6, "issues": ["freeze"]},
        ],
    )
    assert result == {
        "hits": [(4, "black")],
        "false_alarms": [(3, "freeze"), (6, "freeze")],
        "misses": [(3, "black"), (5, "freeze")],
    }


def test_68_injected_pixels_and_negative_controls():
    for start, end in [(16, 22), (68, 72)]:
        anchor = render("holds", start)
        prior = anchor
        for i in range(start + 1, end):
            im = render("holds", i)
            assert im != prior
            assert (
                max(hi for _, hi in ImageChops.difference(im, anchor).getextrema()) == 1
            )
            prior = im
    assert render("holds", 35) == render("holds", 36)
    assert render("slow", 11) != render("slow", 12)
    for i, expected in [
        (23, (181, 82, 191, 94)),
        (67, (100, 64, 128, 112)),
        (71, (75, 111, 76, 112)),
    ]:
        assert (
            ImageChops.difference(render("occluded", i), render("clean", i)).getbbox()
            == expected
        )


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="需要 FFmpeg 和 ffprobe",
)
def test_68_frozen_suite_real_decode_time_track_and_replay_refusal(tmp_path):
    corpus, out = tmp_path / "movies", tmp_path / "result"
    build(corpus)
    pin = digest(corpus / "manifest.json")
    assert (
        digest(corpus / "truth.json")
        == "67846319c7b858d547368550535869294a4cde31aa2e86d1c35ebc537a8cf3c1"
    )
    score = replay(corpus, out, pin)
    assert score["matches"], score["cases"]
    assert sum(r["decoded"] for r in score["cases"].values()) == 432
    assert sum(len(r["hits"]) for r in score["cases"].values()) == 19
    assert [s["start"] for s in read_lines(out / "holds" / "runs.jsonl")] == [
        8,
        17,
        58,
        69,
    ]
    assert [s["end"] for s in read_lines(out / "occluded" / "runs.jsonl")] == [
        24,
        49,
        72,
    ]
    vfr = read_lines(out / "vfr" / "frames.jsonl")
    assert (vfr[24]["ms"], vfr[25]["ms"]) == (1000, 1083.333)
    assert (
        json.loads((out / "pq" / "review.json").read_text())["video"][
            "coverage_complete"
        ]
        is False
    )
    assert (out / "index.html").is_file()
    with pytest.raises(FileExistsError):
        replay(corpus, out, pin)
    with pytest.raises(ValueError, match="摘要"):
        replay(corpus, tmp_path / "new", "0" * 64)
    (corpus / "clean.mov").write_bytes((corpus / "slow.mov").read_bytes())
    with pytest.raises(ValueError, match="变化"):
        replay(corpus, tmp_path / "new", pin)
    assert not (tmp_path / "new").exists()
