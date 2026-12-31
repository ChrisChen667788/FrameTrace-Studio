"""Only statically reviewed packages can register executable actions."""

import json
import re
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

from ..production import compact, fingerprint, need
from ..workbench import verify_json

DOMAINS = {
    "plant": "工业与矿业",
    "power": "电力与课程",
    "bank": "金融与教学",
    "film": "大模型视频",
}
RULES = {
    "plant": "实物认定要有来源，模型修复不得暗改尺寸。图纸不足或机构未签收时不作制造承诺。",
    "power": "保留镜号和工程边界，复核出入平衡与改稿传播。时间线、音频解码长度和容器尾点分开。",
    "bank": "按岗位、事件发生与获知时刻分别投影。练习与答案分包，禁止用回执到达前的事实作答。",
    "film": "先核分母、模型、硬件和证据等级，区分实测、历史、演示与厂商披露，再分配镜头与视觉层级。",
}


def validate_object(obj, cap=900000):
    need(type(obj) is dict, "需要一个 JSON 对象")
    verify_json(obj)
    need(len(compact(obj).encode()) <= cap, "输入超出本地工作单容量，请按对象拆分")

    def visit(o):
        if type(o) == dict:
            for k, v in o.items():
                need(
                    isinstance(k, str)
                    and len(k) <= 120
                    and not k.startswith("__")
                    and k not in ("prototype", "constructor"),
                    "不支持的字段名",
                )
                need(
                    not re.fullmatch(
                        r"(?i)(api_?key|password|authorization|secret|access_token|private_key|cookie)",
                        k,
                    ),
                    "请移除凭证字段",
                )
                visit(v)
        elif type(o) == list:
            for v in o:
                visit(v)
        elif type(o) == str:
            need(
                not re.search(
                    r"(?i)-----BEGIN [\w ]*PRIVATE KEY|bearer\s+[\w.-]{12,}|sk-[a-z0-9_-]{16,}",
                    o,
                ),
                "请移除凭证内容",
            )

    visit(obj)
    from ..pipeline_registry.guard import clean

    return clean(obj, cap)


@lru_cache(maxsize=1)
def registry():
    from . import cases, datafilm, plant

    actions = {}
    for mod in (plant, cases, datafilm):
        for key, item in mod.ACTIONS.items():
            domain = key.partition("_")[0]
            need(
                re.fullmatch("[a-z][a-z0-9_]{1,63}", key)
                and domain in DOMAINS
                and key not in actions,
                "动作代号无效或重复",
            )
            need(
                callable(item["run"])
                and item["tags"]
                and item["title"]
                and item["hint"],
                "能力缺少契约",
            )
            validate_object(item["example"])
            need(
                set(item["requires"]) <= set(item["example"]), "样例不符合必填项 " + key
            )
            need(
                all(
                    re.fullmatch(r"[vnx]\d{3}", v)
                    and (
                        Path(__file__).parents[1] / "studio_ops" / (v + ".py")
                    ).is_file()
                    for v in item["upstream"]
                ),
                "工坊关联不存在 " + key,
            )
            actions[key] = {
                **item,
                "domain": domain,
                "id": key,
                "principle": RULES[domain],
            }
    return actions


@lru_cache(maxsize=1)
def manifest():
    src = Path(__file__).parent / "roadmap.json"
    plan = json.loads(src.read_text()) if src.is_file() else []
    mapping = {t["id"]: t for t in plan}
    data = []
    for k, a in registry().items():
        meta = {
            name: a[name]
            for name in (
                "id",
                "domain",
                "title",
                "hint",
                "tags",
                "requires",
                "upstream",
                "example",
                "principle",
            )
        }
        t = mapping.get(k, {})
        meta.update(
            target=t.get("target", ""),
            source=t.get("source", "本机复盘"),
            accept=t.get("accept", a["hint"]),
            negative=t.get("negative", "输入不符时停止"),
            step=t.get("step", 0),
        )
        data.append(meta)
    data.sort(key=lambda a: a["step"])
    engine = {
        p.name: fingerprint(p.read_text()) for p in Path(__file__).parent.glob("*.py")
    }
    engine["slurry_balance.py"] = fingerprint(
        (Path(__file__).parents[1] / "slurry_balance.py").read_text()
    )
    return {
        "actions": data,
        "domains": DOMAINS,
        "rules": RULES,
        "digest": fingerprint([data, engine]),
        "roadmap": plan,
    }


def example(key):
    return deepcopy(registry()[key]["example"])
