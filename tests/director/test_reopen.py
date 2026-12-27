"""Real local director replay and verifier regression tests. Uses synthetic data only."""

import copy
import io
import json
import subprocess
import sys
from pathlib import Path

import pytest
from pypdf import PdfReader

from tools import director_reopen as replay


def test_fixture_has_two_independently_extractable_pages():
    pages = PdfReader(io.BytesIO(replay.lesson())).pages
    assert [p.extract_text().strip() for p in pages] == [replay.FIRST, replay.OLD]
    assert replay.NEW not in [p.extract_text() for p in pages]


def test_reopen_after_single_edit_with_missing_voice(tmp_path):
    report = tmp_path / "evidence.json"
    cmd = [
        sys.executable,
        "-B",
        str(Path(replay.__file__)),
        "--workspace-parent",
        str(tmp_path),
        "--runs",
        "1",
        "--no-voice",
        "--out",
        str(report),
    ]
    subprocess.run(cmd, check=True, timeout=340)
    evidence = json.loads(report.read_bytes())
    assert evidence["executions"] == 1 and evidence["python_ip_attempts"] == 0
    assert evidence["api_transport"] == "ASGI in-process"
    trial = evidence["runs"][0]
    assert trial["reopened"] and trial["original_edit_rejected"]
    assert trial["first_shot_unchanged"] and trial["second_shot_changed"]
    one, two = trial["revision_1"], trial["revision_2"]
    for item in (one, two):
        assert item["audio_status"] == "unavailable"
        assert any("无声预演" in w for w in item["warnings"])
    assert one["rendered"] == ["S01", "S02"]
    assert two["reused"] == ["S01"] and two["rendered"] == ["S02"]
    assert one["decoded"][0] == two["decoded"][0]
    assert one["decoded"][1] != two["decoded"][1]
    assert any("S02" in text and "35" in text for text in two["review"])
    for key in ["movie.mp4", "S02.mp4", "script.md", "captions.srt", "captions.vtt"]:
        assert one["digests"][key] != two["digests"][key]
        stale = copy.deepcopy(two)
        stale["digests"][key] = one["digests"][key]
        with pytest.raises(ValueError, match="修改范围不符"):
            replay.verify_change(one, stale)
    before = copy.deepcopy(two)
    before["decoded"][0] = "altered"
    with pytest.raises(ValueError, match="第一镜"):
        replay.verify_change(one, before)
    before = copy.deepcopy(two)
    before["decoded"][1] = one["decoded"][1]
    with pytest.raises(ValueError, match="第二镜"):
        replay.verify_change(one, before)
