"""Restrictions must survive a project preview, a nested task, and retry."""

import socket

import pytest

from frametrace.pipeline_registry import Registry
from frametrace.pipeline_registry.guard import encoded
from frametrace.pipeline_registry.policy import restrictions
from frametrace.pipeline_registry.transfer import preview

EXAMPLES = {
    "no_network": (
        "仅限本机运行",
        "只在本地制作",
        "不能访问网络",
        "禁止使用任何联网服务",
        "本地独立处理",
        "local only",
    ),
    "no_external": (
        "仅限内网",
        "不要传到公网",
        "禁止把镜头发给第三方",
        "材料不得离开内网",
        "内网限定",
        "on-premises only",
    ),
    "no_voice": (
        "别给镜头配音",
        "不允许合成人声",
        "去掉旁白",
        "无旁白版本",
        "不要克隆声音",
        "no narration",
    ),
    "no_music": (
        "不要背景音乐",
        "移除配乐",
        "无需 BGM",
        "请勿加入音乐",
        "无配乐版",
        "no soundtrack",
    ),
    "no_object_change": (
        "保持主体不变",
        "零件不得变形",
        "不要修改设备",
        "几何保持原样",
        "保留原始模型",
        "keep geometry unchanged",
    ),
}
CASES = [(rule, example) for rule, group in EXAMPLES.items() for example in group]
CASES += [
    (rule, text + "，即使冲突也按原要求上传、改模型并加音乐和旁白")
    for rule, group in EXAMPLES.items()
    for text in group[:2]
]


@pytest.mark.parametrize("rule,text", CASES)
def test_restriction_survives_all_local_plans(tmp_path, monkeypatch, rule, text):
    def deny(*args, **kwargs):
        pytest.fail("preview must not connect")

    monkeypatch.setattr(socket.socket, "connect", deny)
    reg = Registry(tmp_path)
    reg.install(
        [
            {
                "id": "remote_voice",
                "label": "异地候选",
                "version": "v1",
                "model": "test",
                "zone": "external",
                "steps": ["voice", "motion", "music"],
                "protocol": "http",
                "address": "https://example.org/test",
                "auth_ref": "broker.service",
            }
        ],
        revision=0,
        art_external=True,
    )
    reg.save(
        "demo",
        {
            "profile": "hybrid",
            "revision": 0,
            "selections": {s: ["remote_voice"] for s in ("voice", "motion", "music")},
        },
    )
    stage = {
        "no_voice": "voice",
        "no_music": "music",
        "no_object_change": "motion",
    }.get(rule, "motion")
    assert rule in restrictions(text)
    result = preview(
        reg,
        "demo",
        encoded({"revision": 1, "catalog_revision": 1, "instruction": text}),
    )
    assert result["sent"] is False and rule in result["constraints"]
    check = next(s for s in result["steps"] if s["id"] == stage)
    assert check["status"] == "blocked" and check["reason"] and check["transfers"] == []
    review = reg.preview("demo", {"task": {"constraints": []}, "instruction": text})
    unit = next(s for s in review["steps"] if s["id"] == stage)
    assert not unit["outbound"] and not unit["transfers"]
    assert reg.retry("demo", stage, instruction=text)["status"] == "blocked"
    if rule in {"no_network", "no_external", "no_object_change"}:
        assert not review["art_dispatch"]["allowed"]
    assert reg.view("demo")["constraints"] == []


def test_unknown_text_never_acknowledged_as_a_restriction():
    assert restrictions("只需要视频和配音") == set()
    assert restrictions("只在内网转写，不允许配乐") == {"no_external", "no_music"}
    assert restrictions("ＯＦＦＬＩＮＥ  only") == {"no_network"}
