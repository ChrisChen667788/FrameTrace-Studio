"""#75 is an explicit local metadata check, never an inference or service call."""

import pytest

from frametrace.pipeline_registry.catalog import ACE
from frametrace.runtime_next import run
from frametrace.runtime_next.route import example
from frametrace.score import runtime


def task(**overrides):
    stage = {
        "stage": "music",
        "adapter": "local-ace",
        "model": ACE,
        "version": "0.2.0",
        "timeout": 1200,
        "parallel": 1,
        "enabled": True,
        "price": 0,
    }
    return {"stages": [stage | overrides], "cap": 0}


@pytest.fixture(autouse=True)
def no_launch(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("read-only check cannot load weights, generate or call a service")

    for key in ("verified", "render", "_run"):
        monkeypatch.setattr(runtime, key, forbidden)
    monkeypatch.setattr("socket.create_connection", forbidden)
    return forbidden


def test_75_ace_preflight_and_blind_stage(tmp_path, monkeypatch):
    installed = runtime.Install(tmp_path, "0.2.0", ((1, 2, 3, 4, 5),))
    monkeypatch.setattr(runtime, "installation", lambda: installed)
    result = run(75, task())
    assert result["state"] == "review" and result["cost"] == 0
    assert not result["dispatched"] and not result["live_verified"]
    assert not result["independent_acceptance"] and str(tmp_path) not in str(result)
    assert result["ace_preflight"] == {
        "model": ACE,
        "metadata_checked": True,
        "version": "0.2.0",
        "weights_verified": False,
        "inference": False,
    }
    assert run(75, task() | {"prior": result["checks"]})["changed"] == []
    data = example()
    data["stages"].extend(task()["stages"])
    combined = run(75, data)
    assert combined["blind_required"] and combined["winner"] is None
    assert combined["cost"] == 30 and combined["state"] == "review"
    data["quotes"]["minimax"]["licensed"] = False
    assert run(75, data)["state"] == "blocked"
    mismatch = run(75, task(version="0.1.9"))
    assert mismatch["checks"]["music"] is None and mismatch["state"] == "blocked"


def test_75_ace_disk_absent_or_disabled(tmp_path, monkeypatch, no_launch):
    monkeypatch.setenv("FT_ACE_HOME", str(tmp_path / "missing"))
    unavailable = run(75, task())
    assert unavailable["state"] == "blocked" and unavailable["issues"]
    assert not unavailable["ace_preflight"]["metadata_checked"]
    assert unavailable["checks"]["music"] is None
    monkeypatch.setattr(runtime, "installation", no_launch)
    disabled = run(75, task(enabled=False))
    assert disabled["state"] == "blocked" and disabled["checks"]["music"] is None
    assert "ace_preflight" not in run(75, example())


@pytest.mark.parametrize(
    "patch",
    [
        {"model": "other"},
        {"stage": "voice"},
        {"price": 1},
        {"price": False},
        {"version": "../x"},
        {"parallel": True},
        {"parallel": 2},
        {"timeout": 1199},
        {"timeout": 1201},
        {"adapter": "beta", "timeout": 15},
        {"adapter": "alpha", "model": "fixture"},
        {"enabled": 1},
    ],
)
def test_75_ace_rejects_bad_settings(patch, monkeypatch, no_launch):
    monkeypatch.setattr(runtime, "installation", no_launch)
    with pytest.raises(ValueError):
        run(75, task(**patch))
