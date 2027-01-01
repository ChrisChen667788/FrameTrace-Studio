"""Private workbench operation. The caller supplies a revision-bound plan digest."""

import re
from copy import deepcopy

from ..egress8 import art_ancestry, inspect, keys, sources
from ..production import compact, dump, fingerprint, grid, need, result, spec, text
from ..store import Stale
from ..workbench import unpack
from .catalog import example, manifest, registry, validate_object
from .policy import read
from .router import context, plan, task_hash

SPEC = spec(
    "制作经验助手", "先匹配再执行", grid("body", "材料", {}), text("token", "计划摘要")
)


def resolve(value, prior, budget=None):
    budget = [1000000] if budget is None else budget
    if type(value) == dict:
        if "$from" in value:
            key = value["$from"]
            path = value.get("path", [])
            need(
                type(key) == str
                and key in prior
                and type(path) == list
                and len(path) <= 16
                and set(value) <= {"$from", "path", "expect"},
                "只能引用本次已通过的前序步骤",
            )
            out = prior[key]
            for part in path:
                need(
                    (type(out) == dict and type(part) == str and part in out)
                    or (
                        type(out) == list and type(part) == int and 0 <= part < len(out)
                    ),
                    "依赖路径不存在",
                )
                out = out[part]
            budget[0] -= len(compact(out).encode())
            need(budget[0] >= 0, "引用展开过大")
            if "expect" in value:
                from .media_edges import check_media

                check_media(out, value["expect"])
            return deepcopy(out)
        return {k: resolve(v, prior, budget) for k, v in value.items()}
    if type(value) == list:
        return [resolve(v, prior, budget) for v in value]
    return value


def hashes(value):
    if type(value) == str and re.fullmatch(r"[a-fA-F0-9]{64}", value):
        yield value.lower()
    elif type(value) == dict:
        for x in value.values():
            yield from hashes(x)
    elif type(value) == list:
        for x in value:
            yield from hashes(x)


def permitted(db, pid, project, inputs):
    """Use the same withdrawal rules for suggestions, runs and result writes."""
    refs = set(hashes(inputs)) | keys(project)
    return not inspect(db, art_ancestry(db, pid, refs), [])


def checked_plan(store, pid, v, body):
    from ..decision_local.events import _read
    from .catalog import validate_object

    validate_object(body)
    with store.tx() as db:
        state = read(db, pid, v)
        project = _read(db, pid, v)
        ok = permitted(db, pid, project, body.get("inputs", {}))
    if not ok:
        return {
            "status": "blocked",
            "reason": "素材权限已撤回或过期，暂停匹配",
            "steps": [],
            "options": [],
            "excluded": [],
            "exclusion_reasons": {},
            "context": context(pid, v, project, state),
            "demo": False,
            "token": None,
        }
    # Ranking can start an embedding worker. Do not hold a SQLite writer
    # lock during that work, or return a plan after the underlying state changed.
    proposal = plan(pid, v, project, body, state)
    with store.tx() as db:
        if read(db, pid, v) != state or _read(db, pid, v) != project:
            raise Stale("匹配期间规则或工程变化，请重新匹配")
        need(
            permitted(db, pid, project, body.get("inputs", {})),
            "匹配期间素材权限变化，请重新核对",
        )
    return proposal


def batch(steps, inp, demo=False):
    prior = {}
    sequence = []
    stopped = False
    for step in steps:
        key = step["id"]
        if stopped:
            sequence.append({"id": key, "status": "skipped", "note": "前项未通过"})
            continue
        try:
            args = example(key) if demo else resolve(inp[key], prior)
            validate_object(args)
            out = registry()[key]["run"](args)
            validate_object(out, 3000000)
            passed = out.get("ok") is True
            if passed:
                prior[key] = out
            sequence.append(
                {"id": key, "status": "ok" if passed else "review", "output": out}
            )
            if key == "plant_slurry":
                from .slurry import freeze

                sequence[-1]["worksheet"] = freeze(args, out)
            if key == "plant_circuit":
                from .circuit_review import snapshot

                sequence[-1]["circuit"] = snapshot(args)
            stopped = not passed
        except (
            ValueError,
            KeyError,
            TypeError,
            ArithmeticError,
            IndexError,
            AttributeError,
            AssertionError,
        ) as exc:
            note = str(exc)[:240] if type(exc) == ValueError else "字段结构或取值不符"
            sequence.append({"id": key, "status": "invalid", "note": note})
            stopped = True
    return sequence


def run(ctx, d):
    body = d["body"]
    with ctx.store.tx() as db:
        state = read(db, ctx.pid, ctx.v)
    if d["token"] != fingerprint(
        [context(ctx.pid, ctx.v, ctx.project, state), body, state]
    ):
        raise Stale("计划已变更，请重新匹配后运行")
    proposal = plan(ctx.pid, ctx.v, ctx.project, body, state)
    need(proposal["status"] == "matched", proposal["reason"])
    ctx.advisor_state = state
    inp = body.get("inputs", {})
    demo = proposal["demo"]
    with ctx.store.tx() as db:
        need(
            permitted(db, ctx.pid, ctx.project, inp),
            "受限素材不可处理",
        )
    performed = batch(proposal["steps"], inp, demo)
    metadata = {a["id"]: a for a in manifest()["actions"]}
    for item, step in zip(performed, proposal["steps"]):
        a = metadata[item["id"]]
        item.update(
            title=a["title"],
            signals=step["signals"],
            target=a["target"],
            source=a["source"],
        )
    counts = sum(1 for r in performed if r["status"] == "ok")
    summary = (
        ("样例" if demo else "本机材料")
        + " · "
        + performed[0]["title"]
        + f" · 通过 {counts}/{len(performed)}"
    )
    record = {
        "signature": d["token"],
        "task_digest": task_hash(body["task"]),
        "context": proposal["context"],
        "steps": performed,
        "demo": demo,
        "src": "local",
        "approved": False,
        **({"decision": proposal["decision"]} if "decision" in proposal else {}),
        "internal_only": any(
            "worksheet" in step or "circuit" in step for step in performed
        ),
    }
    need(len(compact(record)) < 8000000, "输出过大，请分批处理")
    dump(ctx, "advisor.json", record)
    refs = sorted(set(hashes(inp)))
    need(len(refs) <= 2000, "原件指纹过多，请分批处理")
    return result(
        summary,
        [{"动作": s["title"], "结果": s["status"]} for s in performed],
        ["仅供本机复核，不替代客户或制造签收"],
        source_hashes=refs,
        **record,
    )


def before_save(db, ctx, result):
    if read(db, ctx.pid, ctx.v) != ctx.advisor_state:
        raise Stale("工程偏好已变更，请重新匹配")
    need(
        permitted(db, ctx.pid, ctx.project, result["data"]["source_hashes"]),
        "受限素材不可留存",
    )
    row = db.execute(
        """select * from studio_run where pid=? and v=? and op='x602'
                  and json_extract(result,'$.data.signature')=? order by seq desc limit 1""",
        (ctx.pid, ctx.v, result["data"]["signature"]),
    ).fetchone()
    if row:
        r = unpack(row)
        need(not inspect(db, *sources(db, r)), "旧成果素材已受限")
        from ..package import digest

        folder = ctx.store.root / ctx.pid / "studio" / r["rid"]
        f = folder / "advisor.json"
        if (
            compact(result) == compact(r["result"])
            and len(r["files"]) == 1
            and f.is_file()
            and not f.is_symlink()
            and f.resolve().is_relative_to(ctx.store.root)
            and digest(f) == r["files"][0]["sha256"] == digest(ctx.out / "advisor.json")
        ):
            return r
