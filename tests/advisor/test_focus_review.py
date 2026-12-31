"""Additional task-language and exclusion cases outside the frozen evaluations."""

import pytest

from frametrace.advisor.concepts import focus
from frametrace.advisor.router import decide, parts, task_hash


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("底流矿浆的含固和水量是否守恒", "plant_slurry"),
        ("分级机返砂的闭路是否完整", "plant_circuit"),
        ("电机转速跟传动速比", "plant_drive"),
        ("短片音轨更换后做增量重建", "film_redo"),
        ("旁白要讲到进风口，画面中有没有被遮挡", "plant_coverage"),
        ("请确认操作人员的两张账单指的是哪一笔。别替他操作。", "bank_resolve"),
        ("把所有照片按重号查重", "plant_photos"),
    ],
)
def test_local_review_pairs_obey_user_routing(prompt, expected):
    result = decide(prompt)
    assert result["status"] == "matched" and [s["id"] for s in result["steps"]] == [
        expected
    ]
    for prefs in ({"disabled": [expected]}, {"avoid": {task_hash(prompt): [expected]}}):
        assert all(s["id"] != expected for s in decide(prompt, prefs=prefs)["steps"])


def test_period_scope_and_negative_clause():
    prompt = "核验旋流器返料闭环。禁止把矿浆固液守恒纳入本次。"
    result = decide(prompt)
    assert "plant_slurry" in result["excluded"]
    assert [s["id"] for s in result["steps"]] == ["plant_circuit"]
    yes, no = parts("看看那次录音。分析原始片段，别重新合成")
    assert no and all("别重新合成" not in p for p in yes)


def test_overwrite_is_not_coverage():
    result = decide("检查宣传片曝光，不能覆盖原稿里的镜头。")
    assert all(s["id"] != "plant_coverage" for s in result["steps"])
    assert not focus("plant_circuit", "回路回路")
    assert not focus("plant_photos", "照片")


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("把课后练习分成两份，学员版和讲师版分开导出，答案留给讲师", "bank_quiz"),
        ("核查学员版是否残留讲师答案和隐藏列", "bank_leaks"),
        ("核对接收方传回的学员卷和讲师卷，题目是否错位", "bank_reopen"),
        ("核对总行客服指引，当时应该适用哪份规定", "bank_rules"),
        ("查询旧建模单的进度，先在三维资产库查重", "plant_reuse"),
        ("对这份MOV做交付规格验收，检查帧率和封装", "film_delivery"),
        ("请比对两组匿名评委对相同题目的投票和耗时", "film_compare"),
    ],
)
def test_distinguish_operation_from_shared_artifact(prompt, expected):
    result = decide(prompt)
    assert [s["id"] for s in result["steps"]] == [expected]
    assert expected not in [
        s["id"] for s in decide(prompt, prefs={"disabled": [expected]})["steps"]
    ]


def test_separate_two_explicit_exam_operations_and_apply_exclusions():
    result = decide("先查试卷是否泄题。然后复开接收方的题包")
    assert [s["id"] for s in result["steps"]] == ["bank_leaks", "bank_reopen"]
    excluded = decide("查学员版是否残留讲师答案。不要复开接收方的题包")
    assert "bank_reopen" in excluded["excluded"]
    assert [s["id"] for s in excluded["steps"]] == ["bank_leaks"]
