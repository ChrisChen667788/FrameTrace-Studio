"""Internal, per-seat blind ballots for an already inspected three-way batch.

This is not an identity provider. A seat is an independently shuffled review
sheet; its checksum detects transfer errors, not a forged evaluator.
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
from contextlib import closing, nullcontext
from itertools import permutations

from .. import desk
from ..egress8 import art_ancestry, inspect
from ..pipeline_registry.guard import clean
from . import _existing, _original, _present, _transaction
from .ballot import render
from .scene import (
    PROVIDERS,
    SLOTS,
    WEIGHTS,
    compact,
    decode,
    grade,
    preview,
    require,
    token,
)

SCHEMA = "ft-art-ballot/1"


def _review_path(store, pid, v):
    require(
        type(pid) is str
        and re.fullmatch("[a-f0-9]{32}", pid)
        and type(v) is int
        and v > 0,
        "请核对工程编号与修订",
    )
    path = store.root / pid / "art-review" / str(v)
    require(
        not any(
            x.is_symlink()
            for x in (path, path.parent, path.parent.parent, path / "art-review.sqlite")
        )
        and (path / "art-review.sqlite").is_file(),
        "当前修订没有可用的本机评审库",
    )
    return path


def _verify_sources(workspace, pid, v, hashes):
    desk.current(workspace, pid, v)
    require(
        not workspace.execute(
            "select 1 from desk_archive where pid=? and archived=1", (pid,)
        ).fetchone(),
        "请先恢复归档项目",
    )
    hashes = art_ancestry(workspace, pid, hashes)
    require(not inspect(workspace, hashes, []), "候选或参考素材许可已撤回或过期")


def _snapshot(db, row, pid, v, *, opening=False):
    public = json.loads(row["public"] or "{}")
    require(
        public.get("status") == "review" and not public.get("issues"),
        "请先完成三家同题技术检查",
    )
    batch = row["batch"]
    brief = json.loads(row["scene"])
    require(
        token(brief) == row["contract"] == public["contract"]
        and public["batch"] == batch,
        "同题委托记录已改变",
    )
    slots = json.loads(row["slots"])
    require(
        slots.keys() == set(SLOTS) and set(slots.values()) == set(PROVIDERS),
        "三家匿名记录不完整",
    )
    cards = public["cards"]
    require([c["id"] for c in cards] == list(SLOTS), "盲评图位不完整")
    hashes = {brief["referenceSha256"]} - {None}
    inputs = {}
    for card in cards:
        provider = slots[card["id"]]
        raw = _original(db, batch, provider)
        h, receipt = db.execute(
            "SELECT checksum,receipt FROM candidates WHERE batch=? AND provider=?",
            (batch, provider),
        ).fetchone()
        if opening:
            require(preview(decode(raw)) == card["preview"], "盲评预览与原件不符")
        inputs[provider] = [h, receipt]
        hashes.add(h)
    frozen = {k: x for k, x in public.items() if k != "panel"}
    snapshot = token(
        [pid, v, slots, frozen, inputs, row["order_key"], row["quotes"], WEIGHTS]
    )
    return public, brief, slots, hashes, snapshot


def _create(row, public, brief, snapshot, body):
    judges = body["judges"]
    cap = body["cap_fen"]
    require(type(judges) is int and 2 <= judges <= 5, "需要 2 至 5 个席位")
    require(
        body["approved"] is True and type(cap) is int and 0 <= cap <= 10**7,
        "请确认等额预算、内部授权与题面脱敏",
    )
    safe = {key: brief[key] for key in ("prompt", "camera", "constraints")}
    clean(safe, 64000)
    require(
        not re.search(
            r"codex|open\s*ai|gpt[ -]?image|seedream|mini\s*max|即梦|海螺",
            compact(safe),
            re.IGNORECASE,
        ),
        "请移除题面中的渠道提示后重新发起同题",
    )
    if public["mode"] == "connector":
        quote = json.loads(row["quotes"])
        providers = quote["providers"]
        require(
            quote["contract"] == row["contract"]
            and quote["ready"] is True
            and len(providers) == 3
            and {c["id"] for c in providers} == PROVIDERS.keys()
            and all(c["configured"] and c["maxCents"] == cap for c in providers)
            and quote["maxCents"] == 3 * cap,
            "三家冻结上限不同或与每家预算不符",
        )
    else:
        require(public["mode"] == "manual", "回片类型不明")
    orders = secrets.SystemRandom().sample(list(permutations(SLOTS)), judges)
    return {
        "snapshot": snapshot,
        "cap": cap,
        "seats": [
            {
                "order": list(order),
                "ticket": secrets.token_hex(24),
                "issued": False,
                "vote": None,
            }
            for order in orders
        ],
    }


def _state(record, decided):
    seats = record["seats"]
    received = [n for n, seat in enumerate(seats, 1) if seat["vote"]]
    return {
        "judges": len(seats),
        "received": received,
        "cap_fen": record["cap"],
        "state": "revealed"
        if decided
        else ("ready" if len(received) == len(seats) else "collecting"),
        "independent_acceptance": False,
    }


def _sheet(seat, number, public, brief):
    images = {c["id"]: c["preview"] for c in public["cards"]}
    material = {
        "brief": {
            key: brief[key]
            for key in (
                "prompt",
                "camera",
                "constraints",
                "width",
                "height",
                "protected",
            )
        },
        "images": [images[s] for s in seat["order"]],
    }
    return {
        "schema": SCHEMA,
        "seat": number,
        "ticket": seat["ticket"],
        "sheet": token(material),
    }, material


def _read_vote(seat, number, public, brief, ballot):
    head, _ = _sheet(seat, number, public, brief)
    require(
        type(ballot) is dict
        and set(ballot) == set(head) | {"ratings", "check"}
        and type(ballot["seat"]) is int
        and all(ballot[k] == x for k, x in head.items()),
        "票据与当前题面、席位或批次不符",
    )
    ratings = ballot["ratings"]
    # Only validate via the canonical scorer. Never trust client totals.
    grade(ratings, dict(zip(SLOTS, PROVIDERS, strict=True)))
    values = [[ratings[slot][k] for k in WEIGHTS] for slot in SLOTS]
    require(
        ballot["check"]
        == token([SCHEMA, number, seat["ticket"], head["sheet"], values]),
        "票据内容已改变，请重新导出",
    )
    return {key: ratings[s] for s, key in zip(SLOTS, seat["order"], strict=True)}


def _tally(record, public, brief, slots):
    ratings = [
        _read_vote(s, n, public, brief, s["vote"])
        for n, s in enumerate(record["seats"], 1)
    ]
    # Require unanimous first place and a unique winner on the lower envelope.
    # This cannot average away a veto or break a tie by provider order.
    votes = []
    for number, r in enumerate(ratings, 1):
        d = grade(r, slots)
        votes.append({"seat": number, "winner": d["winner"], "status": d["status"]})
    floor = {
        s: {key: min(r[s][key] for r in ratings) for key in WEIGHTS} for s in SLOTS
    }
    result = grade(floor, slots)
    if any(
        v["winner"] != result["winner"] or v["status"] != result["status"]
        for v in votes
    ):
        result.update(
            status="disagreement",
            winner=None,
            issues=["各席首选或保守复算结果不一致，保留原稿"],
        )
    return {**result, "votes": votes}


def _load(db, batch, public, snapshot, decided):
    require(
        db.execute("select 1 from sqlite_master where name='blind_panels'").fetchone(),
        "缺少盲评记录",
    )
    row = db.execute(
        "SELECT record,checksum FROM blind_panels WHERE batch=?", (batch,)
    ).fetchone()
    require(
        row and token(json.loads(row["record"])) == row["checksum"],
        "盲评记录缺失或发生变化",
    )
    record = json.loads(row["record"])
    require(
        snapshot == record["snapshot"]
        and public.get("panel") == _state(record, decided),
        "盲评题面、素材、报价或进度已改变",
    )
    return record


def _step(db, row, public, brief, slots, snapshot, action, body):
    batch = row["batch"]
    require(not row["decision"], "本批已揭晓，不再接受收票或重评")
    if action == "start":
        require("panel" not in public, "本批已开始盲评，请继续原有席位")
        record = _create(row, public, brief, snapshot, body)
        db.execute(
            "INSERT INTO blind_panels VALUES(?,?,?)",
            (batch, compact(record), token(record)),
        )
    else:
        record = _load(db, batch, public, snapshot, False)
    response = None
    decision = None
    if action in {"export", "vote"}:
        ballot = body.get("ballot")
        number = (
            body.get("seat")
            if action == "export"
            else (ballot.get("seat") if type(ballot) is dict else None)
        )
        require(
            type(number) is int and 1 <= number <= len(record["seats"]),
            "请核对席位编号",
        )
        seat = record["seats"][number - 1]
        require(not seat["vote"], "该席已收票，不能改分或重复收票")
        if action == "export":
            seat["issued"] = True
            response = {
                "filename": f"review-{number}.html",
                "html": render(*_sheet(seat, number, public, brief)),
            }
        else:
            require(seat["issued"], "请先导出对应匿名评审页")
            _read_vote(seat, number, public, brief, ballot)
            seat["vote"] = ballot
    elif action == "finish":
        require(all(s["vote"] for s in record["seats"]), "请收齐每个席位的评分后再揭晓")
        decision = compact(_tally(record, public, brief, slots))
    public["panel"] = _state(record, decision is not None)
    db.execute(
        "UPDATE blind_panels SET record=?,checksum=? WHERE batch=?",
        (compact(record), token(record), batch),
    )
    db.execute(
        "UPDATE reviews SET public=?,decision=? WHERE batch=?",
        (compact(public), decision, batch),
    )
    return response if response else _present(_existing(db, batch))


def operate(store, pid, v, action, body):
    fields = {
        "start": {"batch", "judges", "approved", "cap_fen"},
        "export": {"batch", "seat"},
        "vote": {"batch", "ballot"},
        "finish": {"batch"},
        "resume": {"batch"},
    }
    require(
        action in fields and type(body) is dict and set(body) == fields[action],
        "请核对盲评操作与字段",
    )
    clean(body, 16384)
    if action == "resume":
        row, *_ = _read(store, pid, v, body["batch"])
        return _present(row)
    path = _review_path(store, pid, v)
    with _transaction(path) as db:
        row = _existing(db, body["batch"])
        public, brief, slots, hashes, snapshot = _snapshot(
            db, row, pid, v, opening=action == "start"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS blind_panels(batch TEXT PRIMARY KEY,record TEXT NOT NULL,checksum TEXT NOT NULL)"
        )
        # Check before disclosure or commit. Any failure rolls back all writes.
        with store.tx() as workspace:
            _verify_sources(workspace, pid, v, hashes)
            return _step(db, row, public, brief, slots, snapshot, action, body)


def _read(store, pid, v, batch, workspace=None):
    path = _review_path(store, pid, v) / "art-review.sqlite"
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        row = _existing(db, batch)
        public, brief, slots, hashes, snapshot = _snapshot(db, row, pid, v)
        require("panel" in public, "需要已启用的多席位盲评")
        record = _load(db, batch, public, snapshot, bool(row["decision"]))
        result = None
        if row["decision"]:
            result = _tally(record, public, brief, slots)
            require(compact(result) == row["decision"], "裁决与盲票复算不符")
        else:
            for n, seat in enumerate(record["seats"], 1):
                if seat["vote"]:
                    _read_vote(seat, n, public, brief, seat["vote"])
    with store.tx() if workspace is None else nullcontext(workspace) as db:
        _verify_sources(db, pid, v, hashes)
    return row, record, result, snapshot, slots


def evidence(store, pid, v, batch, *, workspace=None):
    """Recompute the resolved vote and recheck rights in the caller's scope."""
    row, record, result, snapshot, slots = _read(store, pid, v, batch, workspace)
    require(result is not None, "本批盲评尚未揭晓")
    return {
        "batch": batch,
        "contract": row["contract"],
        "decision_sha256": token([snapshot, record, result]),
        "unanimous": bool(result["winner"]),
        "winner": result["winner"],
        "winner_provider": slots.get(result["winner"]),
        "status": result["status"],
        "manual": json.loads(row["public"])["mode"] == "manual",
        "judges": len(record["seats"]),
        "cap_fen": record["cap"],
        "rights_checked": True,
        "independent_acceptance": False,
    }


def mount(app, get_store, prefix):
    @app.post(prefix + "/panel/{action}")
    def review_panel(pid: str, v: int, action: str, body: dict):
        return operate(get_store(), pid, v, action, body)
