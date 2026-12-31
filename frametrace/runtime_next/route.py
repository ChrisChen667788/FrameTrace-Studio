"""Schema probes are local round trips, never a live API entitlement."""

from __future__ import annotations

from ..art_review.scene import Scene
from ..pipeline_registry.catalog import ACE, ART, STEPS
from ..pipeline_registry.guard import digest, encoded, need, read_json
from .common import fields, flag, name, number, outcome, vector


def _echo(raw, service):
    payload = read_json(raw)
    stage = payload["stage"]
    need(payload["schema"] == "ft-probe/1" and stage in STEPS, "协议或能力未登记")
    return encoded(
        {
            "echo": digest(payload),
            "service": service,
            "media": STEPS[stage][1],
            "protocol": 1,
        }
    )


def _beta(raw):
    # The second test adapter has an envelope with a MIME array.
    payload = read_json(raw)
    need(
        payload["type"] == "capability" and payload["for"]["service"] == "beta",
        "探测封装有误",
    )
    req = payload["for"]
    return encoded(
        {
            "host": "beta",
            "formats": [STEPS[req["stage"]][1]],
            "id": digest(req),
            "version": 1,
        }
    )


def probe(stage, service, model, version):
    request = {
        "schema": "ft-probe/1",
        "stage": stage,
        "model": model,
        "revision": version,
        "service": service,
    }
    need(service in ("alpha", "beta") and stage in STEPS, "未注册的离线适配器")
    if service == "beta":
        raw = read_json(_beta(encoded({"type": "capability", "for": request})))
        fields(raw, "host formats id version")
        reply = {
            "echo": raw["id"],
            "service": raw["host"],
            "media": vector(raw["formats"], 1, 1)[0],
            "protocol": raw["version"],
        }
    else:
        reply = read_json(_echo(encoded(request), service))
    need(
        reply
        == {
            "echo": digest(request),
            "service": service,
            "media": STEPS[stage][1],
            "protocol": 1,
        },
        "服务探测与产物契约不匹配",
    )
    return reply["echo"]


def route(d):
    fields(
        d, "stages cap", ["scene", "quotes", "prior", "approval", "spent", "attempt"]
    )
    budget = number(d["cap"])
    seen = {}
    issues = []
    cost = 0
    extra = {}
    for row in vector(d["stages"], len(STEPS), 1):
        fields(row, "stage adapter version model timeout parallel enabled price")
        stage = row["stage"]
        need(stage in STEPS and stage not in seen, "工序重复或未知")
        local_ace = row["adapter"] == "local-ace"
        price = number(row["price"])
        if local_ace:
            # Lazy import: ordinary offline probes do not depend on the score runtime.
            from ..score import runtime

            need(stage == "music" and row["model"] == ACE, "ACE 型号或工序不匹配")
            name(row["version"])
            number(row["timeout"], runtime.TIMEOUT, runtime.TIMEOUT)
            number(row["parallel"], 1, 1)
            need(price == 0, "本机配乐无供应商订单报价")
            extra["ace_preflight"] = {
                "model": ACE,
                "metadata_checked": False,
                "weights_verified": False,
                "inference": False,
            }
        else:
            need(row["model"] != ACE, "内置 ACE 须使用 local-ace 预检")
            number(row["timeout"], 1, 300)
            number(row["parallel"], 1, 16)
        if stage == "still":
            need(price == 0, "三家静帧使用逐家报价")
        if not flag(row["enabled"]):
            issues.append(STEPS[stage][0] + "已禁用，禁止替补")
            seen[stage] = None
            continue
        if local_ace:
            try:
                installed = runtime.installation()
            except ValueError as exc:
                issues.append(str(exc))
                seen[stage] = None
                continue
            check = extra["ace_preflight"]
            check.update(metadata_checked=True, version=installed.version)
            if installed.version != row["version"]:
                issues.append("配乐安装版本不匹配，请核对本机部署")
                seen[stage] = None
                continue
            # Bind the proof to the deployment without returning paths or file stats.
            seen[stage] = digest([row, check, installed.stamp])
            continue
        cost += price
        proof = probe(stage, row["adapter"], name(row["model"]), name(row["version"]))
        seen[stage] = digest([row, proof])
    order = ["stages", "cap", "attempt", "spent"]
    if seen.get("still"):
        scene = Scene.parse(d["scene"])
        fields(d["quotes"], " ".join(ART))
        for provider in ART:
            q = fields(
                d["quotes"][provider], "model version price licensed consent input"
            )
            name(q["model"])
            name(q["version"])
            cost += number(q["price"])
            if q["input"] != scene.contract:
                issues.append("三家同题的场景摘要不一致")
            if not all([flag(q["licensed"]), flag(q["consent"])]):
                issues.append("缺少许可或本轮同意")
        order.extend(["scene", "quotes"])
        seen["still"] = digest([seen["still"], scene.contract, d["quotes"]])
    elif "still" not in seen:
        need("scene" not in d and "quotes" not in d, "缺少三家同题工序")
    if cost + number(d.get("spent", 0)) > budget:
        issues.append("累计报价超支")
    attempt = number(d.get("attempt", 1), 1, 99)
    stamp = digest([d.get(k) for k in order])
    if d.get("approval", stamp) != stamp or attempt > 1 and d.get("approval") != stamp:
        issues.append("重送或变更需要本轮重新确认")
    prior = d.get("prior", {})
    need(type(prior) is dict and set(prior) <= STEPS.keys(), "前序路由不合法")
    changes = sorted(
        k
        for k in prior.keys() | seen.keys()
        if k not in prior or k not in seen or prior[k] != seen[k]
    )
    return outcome(
        "离线工序契约探测",
        issues,
        checks=seen,
        changed=changes,
        cost=cost,
        plan=stamp,
        live_verified=False,
        blind_required="still" in seen,
        winner=None,
        **extra,
    )


def example():
    scene = {
        "task": "S03",
        "prompt": "浮选工艺厂房",
        "camera": "东南侧",
        "constraints": "保留设备位置",
        "width": 1280,
        "height": 720,
    }
    binding = Scene.parse(scene).contract
    quotes = {
        k: {
            "model": k,
            "version": "v1",
            "price": 10,
            "licensed": True,
            "consent": True,
            "input": binding,
        }
        for k in ART
    }
    return {
        "stages": [
            {
                "stage": k,
                "adapter": "alpha",
                "version": "v1",
                "model": "fixture",
                "timeout": 15,
                "parallel": 1,
                "enabled": True,
                "price": 0,
            }
            for k in ("script", "still")
        ],
        "scene": scene,
        "quotes": quotes,
        "cap": 50,
        "attempt": 1,
    }
