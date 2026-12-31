"""Ambiguous directions prompt for clarification without weakening explicit exclusions."""

import pytest

from frametrace.advisor.router import decide, task_hash


@pytest.mark.parametrize(
    "prompt",
    [
        "大模型训练方法向何处发展",
        "图表的网格坐标轴方向对吗",
        "曲面图中的箭头方向有点怪",
        "坐标系的方向跟显示网格是否相反",
    ],
)
def test_not_face_direction(prompt):
    result = decide(prompt)
    assert not any(step["id"] == "plant_winding" for step in result["steps"])


@pytest.mark.parametrize("negative", ["模型方向", "STL 法线", "三角形朝向"])
def test_negated_direction_cannot_be_restored_by_manual_choice(negative):
    prompt = f"不查{negative}，核对账单消歧"
    with pytest.raises(ValueError, match="明确排除"):
        decide(prompt, manual=["plant_winding"])
    result = decide(prompt, prefs={"prefer": {task_hash(prompt): "plant_winding"}})
    assert result["exclusion_reasons"]["plant_winding"] == "本次明确排除"
    assert not any(step["id"] == "plant_winding" for step in result["steps"])


def test_surface_normal_takes_precedence_over_context_about_coordinates():
    result = decide("沿坐标轴观察这组面片的外法线")
    assert [step["id"] for step in result["steps"]] == ["plant_winding"]
