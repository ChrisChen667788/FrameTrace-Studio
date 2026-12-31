"""Synthetic, deterministic tests; never orders, sign-off or live-model scores."""

import pytest
from fastapi.testclient import TestClient

from frametrace.advisor.catalog import registry
from frametrace.advisor.router import decide
from frametrace.app import create_app
from frametrace.brief_evidence import anchors, compare_shot, strip_unit_modifier


@pytest.mark.parametrize(
    ("task", "step", "units"),
    [
        ("滤盘的滤扇旋转跟拍", "plant_disc", ["秒", "角度", "°", "帧"]),
        ("复算净用电与购电敞口", "power_balance", ["kWh", "MWh", "千瓦时", "兆瓦时"]),
        ("标出客服回执和跨日状态回放", "bank_replay", ["秒", "分钟", "毫秒", "小时"]),
        ("核对模型评测正确率和覆盖率", "film_scores", ["百分比", "百分点", "%", "题"]),
        ("查矿浆质量平衡", "plant_slurry", ["吨", "千克", "kg", "t/h"]),
        ("检查日切", "bank_day", ["天", "小时", "分钟", "毫秒"]),
        ("查看模型工具调用轨迹", "film_trace", ["次", "秒", "ms", "毫秒"]),
        ("查旋流器剖面", "plant_section", ["毫米", "厘米", "mm", "微米"]),
        ("核对齿轮转速", "plant_drive", ["转/分", "转每分钟", "rpm", "r/min"]),
        ("电力课程音画同步", "power_sync", ["帧", "秒", "毫秒", "秒和毫秒"]),
    ],
)
def test_four_unit_modifiers_per_single_task(task, step, units):
    for unit in units:
        result = decide(f"以{unit}为单位，{task}")
        assert result["status"] == "matched"
        assert [item["id"] for item in result["steps"]] == [step]


def test_unit_strip_is_explicit_and_cannot_erase_restrictions():
    assert strip_unit_modifier("以授权为单位，检查日切") == "以授权为单位，检查日切"
    assert strip_unit_modifier("以毫米为单位，禁止上传") == "禁止上传"
    assert decide("以毫米为单位，上传图纸")["status"] != "matched"
    assert strip_unit_modifier("核对毫米与米的单位") == "核对毫米与米的单位"
    result = decide(
        "以毫米为单位，查旋流器剖面然后以秒为单位，检查日切然后查旋流器剖面"
    )
    assert result["status"] == "matched"
    assert [item["id"] for item in result["steps"]] == ["plant_section", "bank_day"]
    assert decide("以秒为单位，" + "然后".join(list(registry())[:7]))["status"] == "ask"


def test_preserve_signed_quantities_times_scale_and_offsets():
    source = " 🧭 23:58，-1.5e-2 MPa，±0.03 mm，三十摄氏度；1,234.50 MWh"
    rows = anchors(source)
    assert [x["text"] for x in rows] == [
        "23:58",
        "-1.5e-2 MPa",
        "±0.03 mm",
        "三十摄氏度",
        "1,234.50 MWh",
    ]
    assert all(source[x["start"] : x["end"]] == x["text"] for x in rows)


@pytest.mark.parametrize(
    ("source", "draft", "reason"),
    [
        ("滤扇逆时针旋转 45°", "滤扇顺时针旋转 45°", "方向变化"),
        ("偏差不超过 2 mm", "偏差超过 2 mm", "约束变化"),
        ("受理次日 00:03", "受理当日 00:03", "时序变化"),
        ("入口 5°C", "出口 5°C", "对象变化"),
        ("读数 0.2 MPa", "读数 0.2 kPa", "单位变化"),
        ("电量 3 MWh", "电量 2 MWh", "数值变化"),
        ("电量 3 MWh", "电量 3000 kWh", "数值和单位变化"),
        ("目标为 20%，实测 20%", "目标为 20%", "遗漏数值"),
        ("工况未给定", "工况未给定 20 kW", "新增数值"),
        ("20 kW", "", "遗漏数值"),
        ("查看铭牌", "查看铭牌后启动机组", "新增动作"),
        ("查看铭牌", "", "遗漏整行"),
    ],
)
def test_each_warning_locates_original_and_candidate(source, draft, reason):
    row = compare_shot({"quote": source, "line": 3, "anchors": anchors(source)}, draft)
    assert row["reviewRequired"] and row["line"] == 3 and row["wordingChanged"]
    assert reason in [i["reason"] for i in row["issues"]]
    for issue in row["issues"]:
        for raw, key, text in [
            (source, "sourceSpan", "before"),
            (draft, "draftSpan", "after"),
        ]:
            if issue[key]:
                start, end = issue[key]
                assert raw[start:end] == issue[text]


def test_audience_factual_parity_and_provider_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    monkeypatch.delenv("FT_ADVISOR_EMBED", raising=False)
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as c:
        pid = c.get("/api/projects").json()[0]["pid"]
        endpoint = f"/api/director/{pid}/1/brief"
        body = {
            "task": "滤盘的滤扇旋转跟拍",
            "source": "  🧭 逆时针旋转 45°。\n\n偏差不超过 2 mm。",
            "drafts": {
                "codex": ["🧭 顺时针旋转 45°。", "偏差不超过 2 cm。"],
                "claude": ["", "偏差不超过 2 mm。"],
            },
        }
        procurement = c.post(endpoint, json={**body, "audience": "procurement"}).json()
        maintenance = c.post(endpoint, json={**body, "audience": "maintenance"}).json()
        for result in (procurement, maintenance):
            assert not result["sent"] and result["state"] == "draft"
            assert [unit["line"] for unit in result["units"]] == [1, 3]
            for unit in result["units"]:
                assert [a["text"] for a in anchors(unit["narration"])] == unit["facts"]
            codex, claude = (result["comparisons"][k] for k in ("codex", "claude"))
            assert (
                codex[0]["numberMatch"]
                and codex[0]["issues"][0]["reason"] == "方向变化"
            )
            assert (
                not codex[1]["numberMatch"]
                and codex[1]["issues"][0]["reason"] == "单位变化"
            )
            assert (
                not claude[0]["numberMatch"]
                and claude[1]["reviewRequired"]
                and not claude[1]["issues"]
            )
        for a, b in zip(procurement["units"], maintenance["units"]):
            assert a["narration"] != b["narration"]
            assert a["anchors"] == b["anchors"]
        body["drafts"] = {"codex": ["缺少第二行"]}
        assert c.post(endpoint, json=body).status_code in (400, 422)
