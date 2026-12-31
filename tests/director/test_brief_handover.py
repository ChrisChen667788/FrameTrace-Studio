"""04 and 09. Project-level cases and evidence-free drafts on the real API."""

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.store import Store


@pytest.fixture
def desk(tmp_path, monkeypatch):
    monkeypatch.delenv("FT_ART_CONFIG", raising=False)
    monkeypatch.delenv("FT_ADVISOR_EMBED", raising=False)
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    monkeypatch.setattr(Store, "submit", lambda *a, **kw: None)
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        film = client.post(
            "/api/new", data={"kind": "film", "text": "培训短片。"}
        ).json()

        def block(*a, **kw):
            pytest.fail("预演不应提交制作任务")

        monkeypatch.setattr(Store, "submit", block)
        yield client, "/api/director/" + film["pid"] + "/1", film


def brief(desk, **body):
    client, prefix, _ = desk
    result = client.post(prefix + "/brief", json=body)
    assert result.status_code == 200, result.text
    return result.json()


@pytest.mark.parametrize("delivery", ["film", "asset", "both"])
def test_case_switch_preserves_deliverables_and_scopes_facts(desk, delivery):
    client, prefix, _ = desk
    initial = client.get(prefix + "/settings").json()
    for name, action, anchor in (
        ("bank", "bank_replay", "23:58"),
        ("film", "film_scores", "90%"),
        ("plant", "plant_disc", "45°"),
        ("power", "power_balance", "75 MWh"),
    ):
        sample = brief(desk, case=name, delivery=delivery)
        assert sample["sample"] and not sample["sent"]
        assert sample["delivery"] == delivery
        assert ("成片" in sample["outputs"]) == (delivery != "asset")
        assert ("可编辑工程" in sample["outputs"]) == (delivery != "film")
        assert [s["id"] for s in sample["steps"]] == [action]
        assert sample["domains"][0]["name"] == sample["steps"][0]["domain"]
        assert anchor in sample["source"]
        assert [u["quote"] for u in sample["units"]] == sample["source"].splitlines()
    assert client.get(prefix + "/settings").json() == initial


def test_industry_name_alone_does_not_take_a_sample_action(desk):
    result = brief(desk, task="矿业", source="仅说明行业。")
    assert result["state"] == "clarify"
    assert not result["steps"] and not result["units"] and not result["sent"]


def test_manual_brief_after_sample_restores_own_comparisons(desk):
    manual = {
        "task": "复算净用电与购电敞口",
        "delivery": "asset",
        "audience": "maintenance",
        "source": "合同已锁定 19 MWh。",
        "drafts": {"codex": ["已锁定 19 MWh。"], "claude": ["已锁定 18 MWh。"]},
    }
    baseline = brief(desk, **manual)
    assert baseline["state"] == "draft"
    assert baseline["comparisons"]["codex"][0]["numberMatch"]
    assert not baseline["comparisons"]["claude"][0]["numberMatch"]
    assert brief(desk, case="film", delivery="film")["sample"]
    client, prefix, _ = desk
    assert (
        400
        <= client.post(prefix + "/brief", json={**manual, "case": "film"}).status_code
        < 500
    )
    assert brief(desk, **manual) == baseline


def test_clarification_and_missing_material_have_different_recovery_steps(desk):
    text = "逆时针旋转 19°。"
    vague = brief(desk, task="帮我优化一下", source=text)
    empty = brief(desk, task="滤盘的滤扇旋转跟拍")
    assert vague["state"] == "clarify" and not vague["steps"]
    assert vague["source"] == text
    assert empty["state"] == "materials" and empty["steps"][0]["id"] == "plant_disc"
    assert empty["reason"] != vague["reason"]
    filled = brief(desk, task=empty["task"], source=vague["source"])
    assert filled["state"] == "draft" and filled["units"][0]["quote"] == text
    assert not filled["sent"] and not filled["sample"]


def test_blank_material_cannot_inherit_prior_sample(desk):
    sample = brief(desk, case="bank")
    blank = brief(desk, task=sample["task"], source="  \n\t")
    assert blank["state"] == "materials"
    assert not blank["units"] and not blank["sample"] and not blank["sent"]


def test_reopen_incomplete_copy_returns_to_supplement_not_autoapproval(desk):
    from tests.director.test_draft_copy import node

    payload = {
        "brief": {
            "task": "复算净用电与购电敞口",
            "source": "",
            "delivery": "asset",
            "audience": "maintenance",
            "codex": "待确认",
            "claude": "",
        },
        "scene": {
            "task": "独立场景",
            "prompt": "原场景 45°",
            "camera": "后视",
            "constraints": "禁止外发",
            "box": "",
            "width": 1280,
            "height": 720,
        },
    }
    pid = desk[2]["pid"]
    saved = node(
        "console.log(JSON.stringify(packDraft(input.pid,1,input.payload)))",
        {"pid": pid, "payload": payload},
    )
    assert brief(desk, case="power")["units"]
    restored = node(
        "console.log(JSON.stringify(unpackDraft(input.pid,1,input.saved)))",
        {"pid": pid, "saved": saved},
    )
    assert restored == payload
    request = {
        k: restored["brief"][k] for k in ("task", "source", "delivery", "audience")
    }
    reopened = brief(desk, **request)
    assert reopened["state"] == "materials" and not reopened["units"]
    assert not reopened["sent"] and not reopened["sample"]
    followup = brief(desk, **{**request, "source": "本期净购电 3 MWh。"})
    assert followup["units"][0]["facts"] == ["3 MWh"]
    assert followup["delivery"] == "asset"
