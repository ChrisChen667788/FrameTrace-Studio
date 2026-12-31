"""Boundary checks require evidence of deployment or network transit."""

import pytest

from frametrace.advisor.router import decide, task_hash

BOUNDARY = "film_boundary"


@pytest.mark.parametrize(
    "task",
    [
        "推理模型内部和外部用户的流向",
        "解释业务模型里的数据流向",
        "模型输入的去向",
        "推理模型的终端用户流向",
        "线下手机展会用户流向",
    ],
)
def test_ambiguous_flow_requests_context(task):
    response = decide(task)
    assert response["status"] == "ask" and not response["steps"]
    assert "起点和终点" in response["reason"]


@pytest.mark.parametrize(
    "task",
    [
        "离线展览现场的人员流向",
        "机房上方云彩的流向",
        "离线视频的音频能不能越过片尾",
        "解释产品功能边界",
        "查看车间材料的去向",
    ],
)
def test_weak_words_do_not_promote_a_boundary_audit(task):
    response = decide(task)
    assert not any(step["id"] == BOUNDARY for step in response["steps"])


@pytest.mark.parametrize(
    "task",
    [
        "民用终端和云侧之间的对话流向",
        "园区试点时敏感数据是否传到外部",
        "他们的字幕语音会不会从内网传到公网",
        "我想知道本机端侧模型有没有联网",
        "手机的语音数据流向",
        "终端是否需要联网",
        "审核片子里的隐私审查",
        "审查端云数据边界",
        BOUNDARY,
    ],
)
def test_boundary_evidence_and_explicit_choices(task):
    result = decide(task)
    assert result["status"] == "matched"
    assert [x["id"] for x in result["steps"]] == [BOUNDARY]


@pytest.mark.parametrize(
    "clause", ["数据流向", "本地边界", "可用范围", "内网到云端的传输"]
)
def test_direct_and_legacy_exclusions_also_bar_overrides(clause):
    task = f"不查{clause}，然后请检查业务日期"
    with pytest.raises(ValueError, match="明确排除"):
        decide(task, manual=[BOUNDARY])
    result = decide(task, prefs={"prefer": {task_hash(task): BOUNDARY}})
    assert result["exclusion_reasons"][BOUNDARY] == "本次明确排除"
    assert not any(step["id"] == BOUNDARY for step in result["steps"])


def test_ambiguity_cannot_revive_disabled_or_avoided_action():
    task = "内部模型的数据流向"
    for prefs in ({"disabled": [BOUNDARY]}, {"avoid": {task_hash(task): [BOUNDARY]}}):
        result = decide(task, prefs=prefs)
        assert result["status"] == "ask"
        assert "跨网传输" not in result["reason"]
        assert BOUNDARY not in {step["id"] for step in result["options"]}
    alias = decide("端云去向核验", prefs={"aliases": {"端云去向核验": BOUNDARY}})
    assert alias["steps"][0]["id"] == BOUNDARY
    assert "项目别名" in alias["steps"][0]["signals"]


@pytest.mark.parametrize(
    "write", ["提交订单", "SUBMIT ORDER", "上传到云端", "调用外部服务"]
)
def test_write_or_dispatch_blocks_entire_request(write):
    result = decide(f"请核对语音数据的出网风险，然后{write}", manual=[BOUNDARY])
    assert result["status"] == "blocked"
    assert result["steps"] == []


def test_unsplit_negative_cannot_dispatch_even_with_manual_selection():
    # Comma followed by 请检查 is not a clause boundary for the conservative parser.
    # Both tasks remain excluded, so the whole request must be rejected.
    result = decide("不查数据流向，请检查业务日期", manual=[BOUNDARY])
    assert result["status"] == "blocked" and not result["steps"]
    assert result["exclusion_reasons"][BOUNDARY] == "本次明确排除"
