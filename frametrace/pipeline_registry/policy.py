"""Resolve deployment restrictions on every preview and again on each retry."""

import re

from .catalog import ART, PROFILES, RESTRICTIONS, STEPS, label, public
from .guard import clean, digest, need, normalized

RULES = {
    "no_network": r"离线|断网|禁网|不出本机|(?:本机|本地)(?:执行|处理|限定)|(?:不|禁止|不得|无需|禁用|关闭|别|勿|严禁|拒绝|不可).{0,7}(?:联网|上网|网络|连网)|offline|no (?:internet|network)",
    "no_external": r"仅内网|只(?:允许|可|走|用)?内网|不出(?:网|域)|(?:不|禁止|不得|无需|禁用|关闭|别|勿|严禁|拒绝|不可).{0,7}(?:外发|上传|外网|公有云|上云|云端)|no (?:cloud|upload)|lan only",
    "no_voice": r"(?:不|禁止|不得|无需|禁用|关闭|别|勿|严禁|拒绝|不可).{0,7}(?:音色|配音|人声|旁白|克隆|声音|语音)|静音|no voice",
    "no_music": r"(?:不|禁止|不得|无需|禁用|关闭|别|勿|严禁|拒绝|不可).{0,7}(?:音乐|配乐|bgm)|静音|no music",
    "no_object_change": r"(?:不|禁止|不得|无需|禁用|关闭|别|勿|严禁|拒绝|不可).{0,6}(?:改|变|换|动|重绘|修改|编辑|重建).{0,4}(?:物体|几何|主体|零件|设备|结构|模型|产品)|(?:锁定|保留|保护).{0,3}(?:物体|几何|模型|零件|主体|设备)|(?:物体|主体|几何|零件|设备|结构|模型).{0,6}(?:锁定|不变|不改|禁止改|不能改|保持原样|保留原样)|do not modify",
}
# Supplement explicit switches with common short instructions. An instruction
# may only add a restriction, never authorize a provider or relax the parent.
SHORT_RULES = {
    "no_network": r"(?:只在|只用|仅在|仅限|仅用)(?:本地|本机)|本地独立|local[ -]only",
    "no_external": r"(?:只在|仅限|仅在|只能在)内网|内网限定|(?:不|勿|禁|别).{0,12}(?:公网|第三方|离开内网|外传|向外发送)|on[ -]premises only",
    "no_voice": r"(?:去掉|移除|取消|无)(?:音色|人声|旁白|配音)|no narration",
    "no_music": r"(?:去掉|移除|取消|无)(?:背景音乐|音乐|配乐|bgm)|no soundtrack",
    "no_object_change": r"(?:零件|模型|设备|主体|结构|几何).{0,4}(?:不得|不能|禁止|不许)(?:变形|调整|编辑|移动|改动)|keep (?:geometry|object) unchanged",
}
OPTIONAL = {"whole", "music", "voice", "motion", "prop"}
SCHEMA = "ft-project/1"


def restrictions(text):
    if text == "":
        return set()
    q = normalized(text)
    return {
        key
        for key, pattern in RULES.items()
        if re.search(pattern, q) or re.search(SHORT_RULES[key], q)
    }


def policy_defaults():
    return {"profile": "desktop", "disabled": [], "constraints": [], "selections": {}}


def as_selection(stage, names, records):
    need(
        type(names) is list
        and all(
            label(e) and e in records and stage in records[e]["steps"] for e in names
        ),
        "端点与工序不匹配",
    )
    if stage == "still":
        need(
            len(names) == 3 and {records[n]["provider"] for n in names} == set(ART),
            "同一场景须包含 Codex Image、Seedream 和 MiniMax 各一份",
        )
        return sorted(names, key=lambda n: ART.index(records[n]["provider"]))
    need(len(names) == 1 or not names and stage in OPTIONAL, "此工序须指定一个执行端")
    return names


def merge(base, patch, records):
    need(type(patch) is dict and not set(patch) - set(base), "未知项目配置项")
    result = {**base, **patch}
    profile = normalized(result["profile"])
    need(profile in PROFILES, "部署模式无效")
    result["profile"] = profile
    for key, allowed in [("disabled", records), ("constraints", RESTRICTIONS)]:
        values = result[key]
        need(
            type(values) is list
            and all(label(n) and n in allowed for n in values)
            and len(set(values)) == len(values),
            "禁用项未登记或重复",
        )
        result[key] = sorted(values)
    updates = patch.get("selections", {})
    need(type(updates) is dict and set(updates) <= set(STEPS), "工序未登记")
    chosen = dict(base["selections"])
    for stage, ids in updates.items():
        if ids is None:
            chosen.pop(stage, None)
        else:
            chosen[stage] = as_selection(stage, ids, records)
    result["selections"] = chosen
    return result


def migrate(data):
    """Read a saved project export or the previous review-only simulator. Never activate it."""
    clean(data)
    need(type(data) is dict, "无效的导入文件")
    if data.get("schema") == SCHEMA:
        need(
            set(data) == {"schema", "project"}
            and type(data["project"]) is dict
            and set(data["project"]) == set(policy_defaults()),
            "配置导入字段无效",
        )
        return data["project"]
    need(
        data.get("type") == "review-only"
        and data.get("active") is False
        and type(data.get("external_cap")) is int
        and data["external_cap"] == 0
        and type(data.get("whole")) is bool,
        "只支持受控配置和禁用的离线预演",
    )
    need(
        set(data) == {"type", "selection", "mode", "active", "whole", "external_cap"}
        and type(data["selection"]) is dict
        and set(data["selection"]) <= set(STEPS),
        "预演字段未登记",
    )
    # Placeholder remote addresses in the previous simulator carry no executable authority.
    need(
        not data["whole"] and not data["selection"].get("whole"),
        "整片托管样例必须由管理员重新登记",
    )
    choice = {}
    for k, v in data["selection"].items():
        if k == "still":
            need(v in ("image_remote", "library", "blender"), "旧美术渠道未登记")
            choice[k] = list(ART)
        elif k == "music" and v == "off":
            choice[k] = []
        else:
            choice[k] = [v]
    return {
        "profile": data["mode"],
        "selections": choice,
        "disabled": [],
        "constraints": [],
    }


def denied(stage, row, profile, disabled, rules):
    if row.get("binding_conflict"):
        return "执行端 ID 存在历史绑定冲突，请切换到其他执行端"
    if not row["enabled"] or row["id"] in disabled:
        return "已停用该执行端"
    if row["zone"] not in PROFILES[profile]:
        return "部署范围不允许该执行端"
    if "no_network" in rules and (
        row["zone"] != "machine" or row["protocol"] in {"http", "sse", "job", "rpc"}
    ):
        return "已禁止联网"
    if "no_external" in rules and row["zone"] == "external":
        return "禁止外发"
    if stage == "whole" and rules:
        return "整片委托无法保证子任务禁令"
    if stage == "voice" and "no_voice" in rules:
        return "已禁止配音"
    if stage == "music" and "no_music" in rules:
        return "已禁止配乐"
    if stage in {"geometry", "prop", "motion", "still"} and "no_object_change" in rules:
        return "主体已锁定，请保留原稿"
    return ""


def transfer_for(row):
    zone = row["zone"]
    network = row["protocol"] in {"http", "sse", "job", "rpc"}
    transport = zone if zone != "machine" else "loopback" if network else "process"
    return {
        "connection": row["id"],
        "zone": zone,
        "transport": transport,
        "requires_auth": row["auth_ref"] is not None,
        "approval_required": network,
    }


def resolve(
    pid,
    revision,
    config,
    records,
    catalog_revision,
    art_external,
    *,
    task=None,
    instruction="",
):
    rules = set(config["constraints"]) | restrictions(instruction)
    disabled = set(config["disabled"])
    profile = config["profile"]
    selected = config["selections"]
    if task is not None:
        sub = merge(config, task, records)
        need(PROFILES[sub["profile"]] <= PROFILES[profile], "子任务不能扩大联网范围")
        rules.update(sub["constraints"])
        disabled.update(sub["disabled"])
        profile = sub["profile"]
        selected = sub["selections"]
    whole = bool(selected.get("whole"))
    steps = []
    for stage, (title, media, default) in STEPS.items():
        ids = selected.get(
            stage, list(ART) if stage == "still" else [default] if default else []
        )
        opts = []
        muted = whole and stage not in {"route", "qc", "handoff", "whole"}
        for row in records.values():
            if stage not in row["steps"]:
                continue
            reason = (
                "整片委托与逐工序采购互斥"
                if muted
                else denied(stage, row, profile, disabled, rules)
            )
            opts.append(
                {
                    **public(row),
                    "enabled": not reason,
                    "reason": reason,
                    "registered": True,
                    "verified": False,
                }
            )
        active = [o for o in opts if o["id"] in ids]
        reason = next((o["reason"] for o in active if o["reason"]), "")
        if muted:
            reason = "整片委托已选，停用分步采购"
        elif len(ids) != len(active):
            reason = "当前服务目录已缺少执行端"
        status = "skipped" if muted or not ids else "blocked" if reason else "planned"
        outbound = [
            o["id"] for o in active if o["zone"] != "machine" and status == "planned"
        ]
        transfers = (
            [transfer_for(records[key]) for key in ids] if status == "planned" else []
        )
        steps.append(
            {
                "id": stage,
                "title": title,
                "media": media,
                "selected": ids,
                "choices": opts,
                "status": status,
                "reason": reason,
                "fallback": "manual_import"
                if stage in ("still", "prop", "motion", "voice")
                else "omit_optional"
                if stage == "music"
                else "pause",
                "outbound": outbound,
                "transfers": transfers,
                "approval_required": any(t["approval_required"] for t in transfers),
            }
        )
    still = next(s for s in steps if s["id"] == "still")
    reason = still["reason"]
    if not reason and (profile != "hybrid" or {"no_network", "no_external"} & rules):
        reason = "仅混合部署且允许外发时可申请同题生成"
    if not reason and not art_external:
        reason = "管理员尚未许可三家图像连接器"
    if not reason and still["selected"] != list(ART):
        reason = "自定义美术执行端需单独验证，不能套用已有连接器"
    spec = {
        "pid": pid,
        "revision": revision,
        "catalog_revision": catalog_revision,
        # A revision number alone can collide across two local installations.
        "catalog_digest": digest([records, art_external]),
        "config": config,
        "profile": profile,
        "rules": sorted(rules),
        "disabled": sorted(disabled),
        "choices": selected,
    }
    return {
        "revision": revision,
        "catalog_revision": catalog_revision,
        "profile": profile,
        "disabled": sorted(disabled),
        "constraints": sorted(rules),
        "steps": steps,
        "art_providers": list(ART),
        "art_dispatch": {
            "allowed": not reason,
            "reason": reason,
            "providers": list(ART),
        },
        "sent": False,
        "fingerprint": digest(spec),
    }
