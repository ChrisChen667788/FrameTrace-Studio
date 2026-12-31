import json

import pytest

from tools import production_lab_replay as replay


def test_offline_evidence_and_no_overwrite(tmp_path, monkeypatch):
    only = {step: replay.registry()[step] for step in [101, 171, 210]}
    monkeypatch.setattr(replay, "registry", lambda: only)
    folder = tmp_path / "local"
    totals = replay.build(folder)
    assert totals["targets"] == 3 and totals["with_files"] == 2
    inventory = json.loads((folder / "inventory.json").read_bytes())
    assert inventory["independent_acceptance"] is False
    index = (folder / "index.html").read_text()
    assert index.count("<article ") == 3
    for row in inventory["rows"]:
        step = row["step"]
        assert f'href="cases/{step}/result.json"' in index
        assert replay.verify(folder / "cases" / str(step), row["manifest_sha256"])[
            "catalog_matches"
        ]
    with pytest.raises(FileExistsError):
        replay.build(folder)


def test_failure_withholds_index(tmp_path, monkeypatch):
    folder = tmp_path / "local"
    monkeypatch.setattr(replay, "verify", lambda *args: {"step": -1})
    with pytest.raises(ValueError):
        replay.build(folder)
    assert not (folder / "index.html").exists()
