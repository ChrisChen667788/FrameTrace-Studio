"""Keep visual content edits and mechanical triangle winding distinct."""

import pytest

from frametrace.advisor.router import decide


@pytest.mark.parametrize(
    "prompt",
    [
        "大模型的方向选择对不对",
        "请看一下模型图上那几个箭头的朝向",
        "这个模型的艺术方向要改吗",
        "图例里的三角形标记方向怎么画",
        "电力模型的输入输出是不是反了",
    ],
)
def test_direction_is_not_enough_to_select_winding(prompt):
    result = decide(prompt)
    assert result["status"] == "ask"
    assert not result["steps"]


@pytest.mark.parametrize(
    "prompt, expected",
    [
        ("看一下铸件 STL 的法线是否向外", "plant_winding"),
        ("封闭曲面上的法向似乎朝里了", "plant_winding"),
        ("帮忙核对 obj 面片的正反朝向", "plant_winding"),
        ("三维模型的法线方向需要核对", "plant_winding"),
        ("精修后架构模型图上节点连线的方向是否改变", "film_invariants"),
        ("把润色版流程图的箭头和底稿对照一下", "film_invariants"),
        ("复查重渲染后的对象端点是否一致", "film_invariants"),
    ],
)
def test_mesh_and_visual_comparison_disambiguation(prompt, expected):
    result = decide(prompt)
    assert result["status"] == "matched"
    assert [step["id"] for step in result["steps"]] == [expected]


def test_new_mesh_signals_obey_constraints():
    prompt = "核对 STL 的面片法向"
    disabled = {"disabled": ["plant_winding"]}
    assert decide(prompt, prefs=disabled)["status"] == "ask"
    assert decide(prompt + "然后发送到厂商")["status"] == "blocked"
    with pytest.raises(ValueError, match="明确排除"):
        decide("不要核对 STL 法线，然后查原文定位", manual=["plant_winding"])
