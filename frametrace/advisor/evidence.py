"""Revision-bound local quotes and repeatable material checks. No model dispatch."""

from time import time

from ..art_review.scene import PROVIDERS
from ..power_review.common import fields
from ..production import compact, fingerprint, need
from ..store import Stale
from . import policy
from .catalog import manifest, registry, validate_object
from .datafilm import checksum, code, integer, rows
from .router import decide, scene_key, task_hash

LIMIT = 1_000_000_000


def pricing(sheet, now):
    """Compare integer CNY fen. Dependent art providers are a single atomic lot."""
    fields(sheet, "ref currency cap spent expires items", "source")
    if "source" in sheet:
        need(type(sheet["source"]) is str, "需要来源文件的摘要")
        checksum(sheet["source"])
    need(sheet["currency"] == "CNY", "仅支持人民币分，不能混合币种")
    expires = integer(sheet["expires"], now + 1, now + 366 * 86400)
    cap = integer(sheet["cap"], 0, LIMIT)
    spent = integer(sheet["spent"], 0, LIMIT)
    costs = {}
    for item in rows(sheet["items"], 1, 60):
        fields(item, "id quantity", "unit art")
        key = item["id"]
        need(
            type(key) is str and key in registry() and key not in costs,
            "动作代号未知或重复",
        )
        qty = integer(item["quantity"], 1, 1_000_000)
        need(("unit" in item) != ("art" in item), "逐项单价与三家同题包只能二选一")
        art = None
        if "art" in item:
            source = fields(
                item["art"],
                "ready planId contract providers maxCents",
                "referenceSha256",
            )
            need(source["ready"] is True, "三家同题报价未齐")
            rates = {}
            for r in rows(source["providers"], 3, 3):
                fields(r, "id maxCents configured model revision", "name")
                name = r["id"]
                need(
                    type(name) is str
                    and name in PROVIDERS
                    and name not in rates
                    and r["configured"] is True
                    and all(
                        isinstance(r[k], str) and r[k].strip()
                        for k in ("model", "revision")
                    ),
                    "三家同题配置不完整",
                )
                rates[name] = integer(r["maxCents"], 0, LIMIT)
            unit = integer(source["maxCents"], 0, LIMIT)
            need(unit == sum(rates.values()), "三家预算与总额不符")
            need(
                all(type(source[k]) is str for k in ("planId", "contract")),
                "请核对同题摘要",
            )
            art = {
                "plan": checksum(source["planId"]),
                "contract": checksum(source["contract"]),
                "rates": rates,
            }
        else:
            unit = integer(item["unit"], 0, LIMIT)
        costs[key] = {
            "quantity": qty,
            "unit": unit,
            "total": integer(qty * unit, 0, LIMIT),
            "art": art,
        }
    return {
        "ref": code(sheet["ref"]),
        "cap": cap,
        "spent": spent,
        "expires": expires,
        "costs": costs,
        "digest": fingerprint(sheet),
    }


def scope(events, task, scene):
    key = task_hash(task)
    project_scene = scene_key(scene)
    return [
        e for e in events if e.get("key") == key and e.get("scene") == project_scene
    ]


def record(store, pid, v, body, now=None):
    """Recheck one reviewed local action. Persist hashes and outcomes only."""
    from .runner import batch, permitted

    validate_object(body)
    fields(body, "op task epoch", "scene sheet id input preview batch rejected current")
    op = body["op"]
    need(op in ("quote", "qc", "style"), "请核对依据类别")
    if op != "style":
        need(not {"batch", "rejected"} & body.keys(), "请单独提交盲评依据")
    preview = body.get("preview", False)
    fetch = "current" in body
    if fetch:
        need(
            body["current"] is True
            and op == "quote"
            and preview is True
            and "sheet" not in body,
            "读取本机来源只支持预演，不可同时提供报价单",
        )
    need(type(preview) is bool and type(body["epoch"]) is int, "请核对预演和修订")
    task = body["task"]
    scene = body.get("scene")
    clock = int(time()) if now is None else now
    event = {
        "op": op,
        "key": task_hash(task),
        "scene": scene_key(scene),
        "revision": v,
        "created": clock,
    }
    from ..decision_local.events import _read

    with store.tx() as db:
        state = policy.read(db, pid, v, clock)
        project = _read(db, pid, v)
        need(permitted(db, pid, project, {}), "项目素材权限受限")
        if state["epoch"] != body["epoch"]:
            raise Stale("规则已变化，请刷新后再试")
        need(
            decide(task, project.kind, project.title, state, scene=scene)["status"]
            != "blocked",
            "权限异常或任务受限，不能登记",
        )
        if op == "quote":
            if fetch:
                from .quotes import current_sheet

                body = {
                    **body,
                    "sheet": current_sheet(
                        db, store.root, pid, v, event["key"], event["scene"], clock
                    ),
                }
            need(
                "sheet" in body and not {"id", "input"} & body.keys(),
                "请单独提交报价单",
            )
            quote = pricing(body["sheet"], clock)
            if "source" in body["sheet"]:
                from .quotes import verify

                quote["source"] = verify(
                    db,
                    store.root,
                    pid,
                    v,
                    event["key"],
                    event["scene"],
                    body["sheet"],
                    clock,
                )
            earlier = scope(state["active"], task, scene)
            if any(
                e["op"] == "quote"
                and e["sheet"].get("source", {}).get("mode") == "reviewed"
                for e in earlier
            ):
                need(
                    quote.get("source", {}).get("mode") == "reviewed",
                    "已核对来源的报价不能用手填或演练单覆盖，请重新核价或先撤销旧依据",
                )
            event.update(id=next(iter(quote["costs"])), sheet=quote)
        elif op == "style":
            from .style_feedback import attach

            attach(store, db, pid, v, body, event, state)
        else:
            need(
                {"id", "input"} <= body.keys() and "sheet" not in body,
                "请提供动作及当前材料",
            )
            key = body["id"]
            need(
                type(key) is str and key in registry() and key not in state["disabled"],
                "动作停用或不存在",
            )
            args = validate_object(body["input"])
            need(args and not has_reference(args), "复检须提供展开后的本步材料")
            need(permitted(db, pid, project, args), "材料权限受限")
            event.update(
                id=key, material=fingerprint(args), catalog=manifest()["digest"]
            )
    if op == "qc":
        # No SQLite writer lock around a potentially slow validator.
        result = batch([{"id": key}], {key: args})[0]
        event.update(outcome=result["status"], proof=fingerprint(result))
    with store.tx() as db:
        clock = int(time()) if now is None else now
        if policy.read(db, pid, v, clock) != state:
            raise Stale("规则已变化，复检结果未登记")
        need(permitted(db, pid, project, args if op == "qc" else {}), "材料权限受限")
        if op == "style":
            from ..art_review.panel import evidence

            need(
                event["panel"] == evidence(store, pid, v, body["batch"], workspace=db),
                "盲评材料或结果变化，请重新核对",
            )
        elif op == "quote":
            need(event["sheet"]["expires"] > clock, "报价已失效")
            if "source" in event["sheet"]:
                from .quotes import recheck

                recheck(db, store.root, pid, event, clock)
        n = state["epoch"] + 1
        if not preview:
            db.execute(
                "insert into advisor_pref values(?,?,?,0)", (pid, n, compact(event))
            )
        return {
            "preview": preview,
            "evidence": event,
            **({"sheet": body["sheet"]} if fetch else {}),
            "rules": policy.read(db, pid, v, clock),
            "dispatched": False,
            "independent_acceptance": False,
        }


def has_reference(value):
    if isinstance(value, dict):
        return "$from" in value or any(has_reference(x) for x in value.values())
    if isinstance(value, list):
        return any(has_reference(x) for x in value)
    return False


def decide_with_evidence(pid, v, project, body, prefs):
    task = body.get("task", "")
    scene = body.get("scene")
    manual = body.get("manual")
    batch_input = body.get("inputs", {})
    scoped = scope(prefs.get("active", []), task, scene)
    rates = next((e for e in reversed(scoped) if e["op"] == "quote"), None)
    checks = {e["id"]: e for e in scoped if e["op"] == "qc"}
    feedback = [e for e in scoped if e["op"] == "avoid" and e.get("reason")]
    held = {k for k in (manual or []) if isinstance(k, str)} | set(batch_input)
    deferred = [e for e in feedback if e["id"] in held and e["reason"] != "permission"]
    if (
        not rates
        and not checks
        and not feedback
        and not any(e["op"] == "prefer" for e in scoped)
    ):
        return decide(task, project.kind, project.title, prefs, manual, scene)
    # Reject older evidence once the operator flags a new fault. A quote
    # cannot waive a failed check or a permissions stop, and vice versa.
    superseded = set()
    issues = {}
    costs = rates["sheet"]["costs"] if rates else {}
    current = manifest()["digest"] if checks else None
    assessments = {}
    for key, event in checks.items():
        status = event["outcome"]
        if event["revision"] != v or event["catalog"] != current:
            status = "revision"
        elif key not in batch_input or body.get("demo"):
            status = "missing"
        elif event["material"] != fingerprint(batch_input[key]):
            status = "changed"
        assessments[key] = {
            "status": status,
            "n": event["n"],
            "proof": event["proof"],
            "material": event["material"],
        }
        if status != "ok":
            issues[key] = {
                "revision": "修订变化",
                "missing": "未提供复检原件",
                "changed": "材料已改变",
                "invalid": "材料无效",
                "review": "质检未通过",
            }[status] + "，需复检"

    def price_error(key):
        if not rates:
            return None
        if rates.get("source_issue"):
            return rates["source_issue"]
        if rates["revision"] != v or rates["expired"]:
            return "报价已过期或需按新修订重报"
        if key not in costs:
            return "本次报价单缺少此动作"
        if (
            not body.get("demo")
            and costs[key]["art"]
            and rates["sheet"].get("source", {}).get("mode") != "reviewed"
        ):
            return "三家同题仍为估算，请核对供应商报价来源"
        if costs[key]["total"] + rates["sheet"]["spent"] > rates["sheet"]["cap"]:
            return "动作报价超出可用预算"
        return None

    for e in feedback:
        k = e["id"]
        if e["reason"] == "quality" and k in checks:
            if checks[k]["n"] > e["n"]:
                if assessments[k]["status"] == "ok":
                    superseded.add(e["n"])
            else:
                issues[k] = "质检反馈后尚未复检"
        if e["reason"] == "budget" and rates:
            if (
                rates["n"] > e["n"]
                and not price_error(k)
                and (
                    body.get("demo")
                    or (
                        rates["sheet"].get("source", {}).get("mode") == "reviewed"
                        and rates.get("latest_original_n", {}).get(k, 0) > e["n"]
                    )
                )
            ):
                superseded.add(e["n"])
            else:
                issues.setdefault(k, price_error(k) or "预算反馈后需核对新的报价来源")
    postpone = {e["n"] for e in deferred if e["n"] not in superseded}
    for event in deferred:
        if event["n"] in postpone:
            issues.setdefault(
                event["id"],
                {
                    "budget": "等待新报价",
                    "quality": "等待本步材料复检",
                    "style": "风格不符，请另选动作或在偏好中撤销反馈",
                    "wrong": "已标为误选，请核对原任务或撤销反馈",
                }[event["reason"]],
            )
    # Keep the original preference history, including wrong/style/permission.
    adjusted = {
        **prefs,
        "active": [e for e in prefs["active"] if e["n"] not in superseded | postpone],
    }
    base = decide(task, project.kind, project.title, adjusted, manual, scene)
    if base["status"] == "blocked":
        return base
    # Recompute with the same project, aliases and disabled actions, without
    # feedback or manual selection. Preserve only IDs for audit, never actions
    # that can be executed from this diagnostic snapshot.
    baseline = decide(
        task,
        project.kind,
        project.title,
        {"aliases": prefs.get("aliases", {}), "disabled": prefs.get("disabled", [])},
    )
    candidates = list(
        dict.fromkeys(
            [s["id"] for s in base["steps"] + base["options"]]
            + list(costs)
            + list(checks)
        )
    )
    for k in candidates:
        if fault := price_error(k):
            issues.setdefault(k, fault)
    initial = [x["id"] for x in base["options"]]
    # Never reinterpret an explicit choice, supplied data or a sequence as
    # a cheaper action. Keep them editable while blocking execution.
    if (
        issues
        and not manual
        and not batch_input
        and not base["steps"]
        and base["status"] == "ask"
    ):
        from .router import parts

        if len(parts(task)[0]) == 1:
            alternative = decide(
                task,
                project.kind,
                project.title,
                adjusted,
                manual,
                scene,
                guards=issues,
            )
            viable = alternative["steps"]
            if (
                len(viable) == 1
                and viable[0]["id"] in initial
                and viable[0]["id"] not in issues
                and registry()[initial[0]]["domain"]
                == registry()[viable[0]["id"]]["domain"]
            ):
                base = alternative
    selected = [r["id"] for r in base["steps"]]
    if base.get("suggested_batches"):
        selected = [k for group in base["suggested_batches"] for k in group]
    total = (
        sum(costs[k]["total"] for k in selected)
        if rates and selected and set(selected) <= costs.keys()
        else None
    )
    reasons = list(dict.fromkeys(issues[k] for k in selected if k in issues))
    if (
        len(selected) > 1
        and total is not None
        and total + rates["sheet"]["spent"] > rates["sheet"]["cap"]
    ):
        reasons.append("整单合计超过可用预算")
    if reasons:
        base.update(status="blocked", reason="。".join(reasons))
    elif not selected and issues and base["status"] == "ask":
        base["reason"] = "请核对报价、材料复检和原动作依据后再选择"
    base["excluded"] = sorted(set(base["excluded"]) | issues.keys())
    base["exclusion_reasons"].update(issues)
    base["options"] = [x for x in base["options"] if x["id"] not in issues]
    base["decision"] = {
        "before": [r["id"] for r in baseline["options"]],
        "selected": selected,
        "feedback": [
            {
                "n": e["n"],
                "id": e["id"],
                "reason": e.get("reason", "prefer"),
                **(
                    {
                        "panel": e["panel"],
                        "rejected": e["rejected"],
                        "quote_n": e["quote_n"],
                    }
                    if "panel" in e
                    else {}
                ),
            }
            for e in scoped
            if e["op"] == "prefer" or e.get("reason")
        ],
        "after": [x["id"] for x in base["options"]],
        "issues": issues,
        "quote": rates,
        "total": total,
        "checks": assessments,
        "recovered": sorted(superseded),
        "dispatched": False,
    }
    return base
