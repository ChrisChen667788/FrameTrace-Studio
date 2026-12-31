import json
from copy import deepcopy

import pytest

from tools.render_cache_diagnosis import diagnose, main


def sample():
    return {
        "fps": 24,
        "audio": False,
        "audio_status": "off",
        "font_hashes": [["sensitive", 0]],
        "ffmpeg": "local-tool",
        "shots": [
            {
                "id": "private_ID",
                "picture_key": "a" * 64,
                "background_sha256": None,
                "source": "confidential",
                "frames": 48,
                "cached": False,
                "picture_cached": False,
                "mux_cached": False,
                "audio_cached": False,
            }
        ],
    }


def test_missing_and_changed_signatures_and_duration():
    old = sample()
    new = deepcopy(old)
    diff = diagnose(old, new)
    assert diff["after"]["all_picture_missed"]
    assert diff["shots"][0]["observation"] == "picture_miss_key_same"
    new.update(fps=48, font_hashes=[["different", 1]])
    new["shots"][0].update(picture_key="b" * 64, frames=96, background_sha256="c" * 64)
    result = diagnose(old, new)
    item = result["shots"][0]
    assert item["observation"] == "picture_miss_key_changed"
    assert (
        item["change"]["frames"] == "changed" and item["change"]["duration"] == "same"
    )
    assert item["change"]["background_sha256"] == "changed"
    assert result["environment"]["font_hashes"] == "changed"
    assert result["environment"]["pillow"] == "unknown"
    assert item["after"]["mux_cached"] is None


def test_mux_miss_not_picture_redraw():
    new = sample()
    new.update(audio=True, audio_status="local_tingting")
    new["shots"][0].update(picture_cached=True, audio_cached=True)
    report = diagnose(sample(), new)
    assert not report["after"]["all_picture_missed"]
    assert report["after"]["mux_cached"]["miss"] == 1
    assert report["sequence"]["audio_status"] == "changed"
    assert report["shots"][0]["observation"] == "picture_hit_not_fully_reused"
    assert report["shots"][0]["after"]["cache_flags_consistent"]
    new["shots"][0].update(cached=True)
    assert not diagnose(sample(), new)["shots"][0]["after"]["cache_flags_consistent"]


def test_exact_id_matching_and_unknown_flags():
    old = sample()
    old["shots"].append({"id": "gone", "frames": 5})
    new = sample()
    new["shots"].insert(0, {"id": "added", "frames": 12})
    result = diagnose(old, new)
    added, moved, removed = result["shots"]
    assert added["observation"] == "added" and removed["observation"] == "removed"
    assert (moved["before"]["row"], moved["after"]["row"]) == (1, 2)
    assert result["after"]["all_picture_missed"] is None
    assert result["after"]["picture_cached"]["unknown"] == 1


def test_no_raw_values_or_errors_in_cli(tmp_path, capsys):
    src = tmp_path / "private_path.json"
    raw = json.dumps(sample())
    src.write_text(raw)
    assert main([str(src)] * 2) == 0
    text = capsys.readouterr().out
    for private in (
        "private_ID",
        "confidential",
        "local-tool",
        "sensitive",
        "a" * 64,
        str(src),
    ):
        assert private not in text
    assert src.read_text() == raw
    src.write_text('{"secret":"private_ID","secret":1}')
    assert main([str(src)] * 2) == 2
    error = capsys.readouterr().err
    assert "private" not in error


@pytest.mark.parametrize(
    "bad",
    [
        {"id": "PRIVATE_id"},
        {"id": "b", "frames": True},
        {"id": "b", "picture_cached": 1},
        {"id": "b", "picture_key": "x"},
    ],
)
def test_damaged_row_or_duplicate_id(bad):
    new = sample()
    new["shots"].append({"frames": 24, **bad})
    with pytest.raises(ValueError):
        diagnose(sample(), new)
