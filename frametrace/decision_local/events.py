"""Revision-bound workbench corrections. Never bootstrap a Store in another process."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from ..advisor import policy, router
from ..advisor.catalog import validate_object
from ..decision_next import check, journal, key, names, seq
from ..projects import Project, validate_change
from ..store import Store


class ExistingWorkspace:
    """Reuse the revision writer without first-launch demos or resetting running builds."""

    save_tx = Store.save_tx

    def __init__(self, path):
        self.root = Path(path).resolve(strict=True)

    @contextmanager
    def tx(self):
        path = self.root / "workspace.sqlite"
        check(path.is_file() and not path.is_symlink(), "请选择现有工作区")
        with (
            closing(
                sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=8)
            ) as db,
            db,
        ):
            db.row_factory = sqlite3.Row
            db.execute("pragma foreign_keys=on")
            db.execute("begin immediate")
            yield db


def _read(db, pid, v):
    return Project.model_validate_json(
        db.execute(
            "select body from revision where pid=? and v=?", (pid, v)
        ).fetchone()[0]
    )


def _change(store, db, pid, v, field, before, after, reason):
    project = _read(db, pid, v)
    check(field in ("title", "theme", "voice"), "只允许修改工程标题、主题或旁白开关")
    body = project.model_dump()
    check(
        type(before) is type(body[field]) and before == body[field],
        "原值已变化，请重新核对",
    )
    check(type(after) is type(before) and before != after, "请提供不同且类型正确的新值")
    body[field] = after
    new = validate_change(project, Project.model_validate(body))
    check(getattr(new, field) == after, "请核对空白字符")
    return store.save_tx(db, pid, v, new, reason)


def _current_preference(state, task_key, scene):
    return next(
        (
            e
            for e in reversed(state["active"])
            if e["op"] == "prefer" and e["key"] == task_key and e.get("scene") == scene
        ),
        None,
    )


def corrections(store, pid, v, body):
    """Apply one whole batch, or preview it by rolling back the same SQL writes."""
    validate_object(body)
    check(
        set(body) <= {"events", "preview"} and type(body.get("preview", False)) is bool
    )
    check(type(v) is int and v > 0)
    key(pid)
    with store.tx() as db:
        db.execute("savepoint correction_preview")
        state = policy.read(db, pid, v)
        history = {}
        if db.execute(
            "select 1 from sqlite_master where type='table' and name='correction'"
        ).fetchone():
            history = {
                r[0]: json.loads(r[1])
                for r in db.execute(
                    "select id,payload from correction where pid=? order by rowid",
                    (pid,),
                )
            }
        if not body:
            return {
                "revision": v,
                "events": list(history.values()),
                "epoch": state["epoch"],
                "refunded": False,
            }
        pending = []
        impact = []
        for incoming in seq(body["events"]):
            check(type(incoming) is dict)
            event = incoming.copy()
            event_id = key(event["id"])
            check(event_id not in history, "重复事件")
            op = event["action"]
            check(op in ("undo", "edit", "prefer", "order"))
            start = v
            if op == "undo":
                check(set(event) == {"id", "action", "target"})
                original = history.get(key(event["target"]))
                check(original, "未找到本工程的原事件")
                check(
                    original["action"] in ("prefer", "edit"),
                    "订单不可本地撤销或退款，不能反转撤销",
                )
                check(
                    not any(
                        r.get("target") == event["target"] for r in history.values()
                    ),
                    "重复撤销",
                )
                tasks = original["tasks"]
                start = original["revision"]
                if original["action"] == "prefer":
                    active = _current_preference(
                        state, original["key"], original.get("scene")
                    )
                    check(
                        active and active["n"] == original["preference"],
                        "仅能撤销仍有效的当前首选，请核对后续纠偏",
                    )
                    change = {"op": "undo", "ref": original["preference"]}
                    state = policy.edit(
                        db, pid, v, {"epoch": state["epoch"], "changes": [change]}
                    )
                else:
                    check(original["revision"] + 1 == v, "存在后续修订，请先复核差异")
                    v = _change(
                        store,
                        db,
                        pid,
                        v,
                        original["field"],
                        original["after"],
                        original["before"],
                        "撤销本机编辑",
                    )
            else:
                tasks = names(event["tasks"])
                fields = {"id", "action", "tasks", "before", "after"}
                if op == "edit":
                    check(set(event) == fields | {"field"})
                    v = _change(
                        store,
                        db,
                        pid,
                        v,
                        event["field"],
                        event["before"],
                        event["after"],
                        "本机编辑",
                    )
                elif op == "order":
                    check(
                        set(event) == fields
                        and event["before"] is None
                        and event["after"] in ("inflight", "charged"),
                        "仅记录在途或已收费状态",
                    )
                else:
                    check(set(event) - {"days", "scene"} == fields | {"task"})
                    task = event.pop("task")
                    task_key = router.task_hash(task)
                    scope = router.scene_key(event.get("scene"))
                    active = _current_preference(state, task_key, scope)
                    check(
                        (active["id"] if active else None) == event["before"],
                        "首选原值不一致",
                    )
                    change = {
                        "op": "prefer",
                        "task": task,
                        "id": event["after"],
                        "days": event.get("days", 0),
                    }
                    if "scene" in event:
                        check(scope is not None, "请提供本地用户代号、阶段和证据类别")
                        change["scene"] = event["scene"]
                        event["scene"] = scope
                    state = policy.edit(
                        db, pid, v, {"epoch": state["epoch"], "changes": [change]}
                    )
                    event.update(preference=state["epoch"], key=task_key)
                event["revision"] = start
            pending.append(event)
            history[event_id] = event
            impact.append(
                {
                    "id": event_id,
                    "tasks": tasks,
                    "from_revision": start,
                    "to_revision": v,
                }
            )
        saved = journal(db, pid, pending)
        preview = body.get("preview", False)
        if preview:
            db.execute("rollback to correction_preview")
        db.execute("release correction_preview")
        return {
            "preview": preview,
            "applied": not preview,
            "revision": v,
            "epoch": state["epoch"],
            "impact": impact,
            "events": saved["events"][-len(pending) :],
            "refunded": False,
            "cancelled": False,
        }


def workspace(command, path, pid, v, body):
    store = ExistingWorkspace(path)
    if command == "events":
        return corrections(store, pid, v, body)
    if command == "plan":
        from ..advisor.runner import checked_plan

        return checked_plan(store, pid, v, body)
    with store.tx() as db:
        if command == "preferences" and body:
            return policy.edit(db, pid, v, body)
        check(command == "preferences")
        return policy.read(db, pid, v)
