"""Local, project-scoped, three-way still-image review. See README.md for the adapter protocol."""

from __future__ import annotations

import json
import secrets
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from .bridge import UnconfirmedHTTP, estimate, invoke, settings
from .scene import (
    PROVIDERS,
    SLOTS,
    Scene,
    as_png,
    compact,
    decode,
    digest,
    examine,
    grade,
    require,
    token,
)

__all__ = [
    "analyze",
    "dispatch",
    "get_review",
    "latest",
    "plan",
    "select",
    "selected_image",
    "source_hashes",
]


@contextmanager
def _transaction(root):
    folder = Path(root)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "art-review.sqlite"
    require(not path.is_symlink(), "不允许链接到其他工程的评审库")
    with closing(sqlite3.connect(path, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS reviews (
                batch TEXT UNIQUE NOT NULL, scene TEXT NOT NULL, contract TEXT NOT NULL,
                order_key TEXT UNIQUE, quotes TEXT, slots TEXT NOT NULL, public TEXT,
                decision TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS candidates (
                batch TEXT NOT NULL, provider TEXT NOT NULL, receipt TEXT,
                checksum TEXT, raw BLOB, PRIMARY KEY (batch, provider)
            );
        """)
        db.execute("BEGIN IMMEDIATE")
        yield db


def _existing(db, batch):
    require(isinstance(batch, str) and len(batch) == 32, "批次号错误")
    row = db.execute("SELECT * FROM reviews WHERE batch=?", (batch,)).fetchone()
    require(row is not None, "当前工程没有此评审批次")
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='blind_panels'").fetchone():
        panel = db.execute(
            "SELECT 1 FROM blind_panels WHERE batch=?", (batch,)
        ).fetchone()
        require(
            bool(panel) == ("panel" in json.loads(row["public"] or "{}")),
            "多席位盲评记录不匹配",
        )
    return row


def _present(row):
    if not row["public"]:
        return {
            "batch": row["batch"],
            "contract": row["contract"],
            "status": "blocked",
            "issues": ["提交中或受理未知，已冻结重发，请先核查原订单"],
            "cards": [],
        }
    result = json.loads(row["public"])
    if row["decision"]:
        result["decision"] = json.loads(row["decision"])
    return result


def _reserve(db, scene, order_key=None, quotes=None):
    batch = uuid4().hex
    providers = list(PROVIDERS)
    secrets.SystemRandom().shuffle(providers)
    slots = dict(zip(SLOTS, providers, strict=True))
    db.execute(
        "INSERT INTO reviews(batch,scene,contract,order_key,quotes,slots) VALUES(?,?,?,?,?,?)",
        (
            batch,
            compact(scene.brief),
            scene.contract,
            order_key,
            compact(quotes),
            compact(slots),
        ),
    )
    return batch, slots


def _finish(root, scene, batch, slots, replies, mode, failures=None):
    cards = []
    records = []
    seen = {}
    for slot, provider in slots.items():
        receipt, image = replies.get(provider, (None, None))
        raw = None
        try:
            if mode == "connector" and receipt is None:
                reason = {429: "服务限流（429）", 503: "服务不可用（503）"}.get(
                    (failures or {}).get(provider), "未取得有效回执"
                )
                raise ValueError(
                    reason + "。受理状态待核，禁止自动重投。请凭原批次核账"
                )
            if not image:
                raise ValueError("缺少候选图")
            card, pixels, raw = examine(scene, image)
            if pixels in seen:
                for item in (card, seen[pixels]):
                    if "候选图重复" not in item["issues"]:
                        item["issues"].append("候选图重复")
            seen[pixels] = card
        except ValueError as err:
            card = {"width": 0, "height": 0, "preview": "", "issues": [str(err)]}
        cards.append(dict(card, id=slot))
        records.append((batch, provider, receipt, digest(raw) if raw else None, raw))
    issues = [f"{card['id']} · {msg}" for card in cards for msg in card["issues"]]
    result = {
        "batch": batch,
        "contract": scene.contract,
        "status": "blocked" if issues else "review",
        "cards": cards,
        "issues": issues,
        "mode": mode,
        "referenceSha256": scene.brief["referenceSha256"],
    }
    from ..photo_library import mark_candidates

    mark_candidates(root, scene, records)
    with _transaction(root) as db:
        db.executemany("INSERT INTO candidates VALUES(?,?,?,?,?)", records)
        db.execute(
            "UPDATE reviews SET public=? WHERE batch=?", (compact(result), batch)
        )
    return result


def analyze(root, payload):
    """Import three local stills for anonymous judging. Attribution is operator-declared."""
    scene = Scene.parse(payload, extras={"images"})
    images = payload.get("images")
    require(
        type(images) is dict and set(images) <= set(PROVIDERS), "请按三家固定标识导入"
    )
    with _transaction(root) as db:
        batch, slots = _reserve(db, scene)
    local = {k: (None, value) for k, value in images.items()}
    return _finish(root, scene, batch, slots, local, "manual")


def plan(root, payload):
    """Pure preflight. A configured adapter is not evidence of a successful model order."""
    return estimate(root, Scene.parse(payload), settings())


def dispatch(
    root, payload, *, before_send=None, after_accept=None, on_new=None, check_send=None
):
    """Freeze an intent once per project. Do not retry after unknown acceptance."""
    scene = Scene.parse(payload, extras={"planId", "approved", "maxCents"})
    config = settings()
    quote = estimate(root, scene, config)
    require(quote["ready"], "需先登记三家本地连接器")
    require(payload.get("approved") is True, "未明确批准本批任务")
    require(
        payload.get("planId") == quote["planId"], "项目、场景或配置已改变，请重新预检"
    )
    require(
        type(payload.get("maxCents")) is int
        and payload["maxCents"] == quote["maxCents"],
        "三家合计上限不一致，请重新预检",
    )
    # A configuration change can never authorize duplicate billing for the same brief.
    with _transaction(root) as db:
        previous = db.execute(
            "SELECT * FROM reviews WHERE order_key=?", (scene.contract,)
        ).fetchone()
        if previous:
            return {**_present(previous), "reused": True}
        # Only new, validated orders may reserve money. A failed hold rolls
        # back the review row, leaving a corrected budget eligible for review.
        batch, slots = _reserve(db, scene, scene.contract, quote)
        if on_new is not None:
            hooks = on_new()
            before_send = hooks.get("before_send", before_send)
            after_accept = hooks.get("after_accept", after_accept)

    def run(provider):
        try:
            if check_send is not None:
                check_send()
            order = before_send(provider) if before_send else token([batch, provider])
            return invoke(scene, provider, config[provider], order, after_accept), None
        except UnconfirmedHTTP as failure:
            return (None, None), failure.status
        except Exception:  # noqa: BLE001 - isolate adapter failures and suppress private details
            # Third-party handlers may include account details in exception strings.
            # The accepted/unknown distinction belongs to the ledger, never re-submit.
            return (None, None), None

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="ft-art") as pool:
        results = dict(zip(PROVIDERS, pool.map(run, PROVIDERS), strict=True))
    return _finish(
        root,
        scene,
        batch,
        slots,
        {k: r[0] for k, r in results.items()},
        "connector",
        {k: r[1] for k, r in results.items()},
    )


def source_hashes(root, batch):
    """Original input digests for the project permission gate, without ballot linkage."""
    with _transaction(root) as db:
        row = _existing(db, batch)
        brief = json.loads(row["scene"])
        require(token(brief) == row["contract"], "原始委托记录已改变")
        hashes = {brief.get("referenceSha256")}
        for candidate in db.execute(
            "SELECT checksum FROM candidates WHERE batch=?", (batch,)
        ):
            hashes.add(candidate["checksum"])
        hashes.discard(None)
        return sorted(hashes)


def get_review(root, batch):
    with _transaction(root) as db:
        return _present(_existing(db, batch))


def latest(root):
    with _transaction(root) as db:

        def query(condition):
            row = db.execute(
                "SELECT * FROM reviews " + condition + " ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            return _present(row) if row else None

        return {
            "last": query(""),
            "lastWinner": query("WHERE json_extract(decision,'$.status')='winner'"),
        }


def _original(db, batch, provider):
    record = db.execute(
        "SELECT raw,checksum FROM candidates WHERE batch=? AND provider=?",
        (batch, provider),
    ).fetchone()
    require(
        record and record["raw"] and digest(record["raw"]) == record["checksum"],
        "原图缺失或内容变化，请重新核验",
    )
    return record["raw"]


def select(root, payload):
    """Commit one immutable ballot per anonymous permutation. No favorite or tie break."""
    require(
        type(payload) is dict and set(payload) == {"batch", "ratings"},
        "请提交批次及评分",
    )
    batch = payload["batch"]
    with _transaction(root) as db:
        row = _existing(db, batch)
        require(
            row["public"] and json.loads(row["public"])["status"] == "review",
            "缺少通过技术检查的三家候选",
        )
        require(
            "panel" not in json.loads(row["public"]),
            "本批已锁定多席位盲评，请按原席位收票",
        )
        slots = json.loads(row["slots"])
        decision = grade(payload["ratings"], slots)
        for provider in PROVIDERS:
            _original(db, batch, provider)
        if row["decision"]:
            require(json.loads(row["decision"]) == decision, "已揭晓的批次不能改分")
            return decision
        db.execute(
            "UPDATE reviews SET decision=? WHERE batch=?", (compact(decision), batch)
        )
        return decision


def selected_image(root, batch):
    """Return the chosen full-size image as metadata-free PNG. Never substitute a runner-up."""
    with _transaction(root) as db:
        row = _existing(db, batch)
        choice = json.loads(row["decision"] or "{}").get("winner")
        require(choice in SLOTS, "本批尚无合格首选")
        raw = _original(db, batch, json.loads(row["slots"])[choice])
    return as_png(decode(raw))


def selected_sources(root, batch):
    """Track the selected original and input reference, never the two other entries."""
    with _transaction(root) as db:
        row = _existing(db, batch)
        winner = json.loads(row["decision"] or "{}").get("winner")
        require(winner in SLOTS, "本批尚无合格首选")
        raw = _original(db, batch, json.loads(row["slots"])[winner])
        return sorted(
            {digest(raw), json.loads(row["scene"]).get("referenceSha256")} - {None}
        )
