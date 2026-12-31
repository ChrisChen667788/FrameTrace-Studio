"""Explicit, scoped style rejection backed by a completed local review."""

from ..art_review.panel import evidence
from ..production import need
from .catalog import registry


def attach(store, db, pid, v, body, event, state):
    from .evidence import scope

    need(
        {"batch", "id", "rejected"} <= body.keys()
        and not {"input", "sheet"} & body.keys()
        and body.get("scene") is not None,
        "请指定完整场景、动作、已揭晓批次和不采用的候选",
    )
    key = body["id"]
    need(
        type(key) is str and key in registry() and key not in state["disabled"],
        "动作停用或不存在",
    )
    need(body["rejected"] in ("A", "B", "C"), "请选择不采用的候选")
    panel = evidence(store, pid, v, body["batch"], workspace=db)
    need(
        panel["unanimous"] and panel["winner"] != body["rejected"],
        "仅可关联一致裁决中未胜出的候选",
    )
    related = scope(state["active"], body["task"], body["scene"])
    quote = next((e for e in reversed(related) if e["op"] == "quote"), None)
    need(
        quote and quote["revision"] == v and not quote["expired"],
        "请先登记本次同题任务的完整报价",
    )
    art = quote["sheet"]["costs"].get(key, {}).get("art")
    need(
        art
        and art["contract"] == panel["contract"]
        and set(art["rates"].values()) == {panel["cap_fen"]},
        "动作的三家题面或统一预算与盲评不符",
    )
    need(
        not any(
            e.get("panel", {}).get("batch") == body["batch"] and e["id"] == key
            for e in state["active"]
        ),
        "本批已关联到该动作",
    )
    # Never infer a supplier preference from feedback or relax permissions.
    event.update(
        op="avoid",
        reason="style",
        id=key,
        panel=panel,
        rejected=body["rejected"],
        quote_n=quote["n"],
    )


def valid_record(db, pid, v, entry):
    """Re-read sealed votes and current rights; failure never revives a rejected action."""
    import sqlite3
    from pathlib import Path
    from types import SimpleNamespace

    try:
        if entry["revision"] != v:
            return False
        file = next(
            (row[2] for row in db.execute("pragma database_list") if row[1] == "main"),
            None,
        )
        if not file:
            return False
        current = evidence(
            SimpleNamespace(root=Path(file).resolve().parent),
            pid,
            v,
            entry["panel"]["batch"],
            workspace=db,
        )
        return current == entry["panel"]
    except (sqlite3.Error, OSError, ValueError, KeyError, TypeError, RecursionError):
        return False
