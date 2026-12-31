"""Project photo index. Identity is computed from uploaded bytes, never file names."""

import base64
import re
import sqlite3
from contextlib import closing
from pathlib import Path
from unicodedata import normalize

from . import art_review
from .art_review.scene import PROVIDERS, as_png, decode, digest, preview, token, unbox
from .pipeline_registry.guard import clean, need
from .source_review import _current
from .studio_ops.v102 import permission


def _schema(db):
    # Individual statements preserve the caller's SQLite transaction.
    for sql in (
        """CREATE TABLE IF NOT EXISTS photo_images(
        pid TEXT,sha TEXT,pixels TEXT,kind TEXT,fmt TEXT,width INTEGER,height INTEGER,raw BLOB,
        PRIMARY KEY(pid,sha))""",
        "CREATE INDEX IF NOT EXISTS photo_visual ON photo_images(pid,pixels)",
        "CREATE INDEX IF NOT EXISTS photo_kind ON photo_images(pid,kind)",
        """CREATE TABLE IF NOT EXISTS photo_ids(
        n INTEGER PRIMARY KEY,pid TEXT,name TEXT,sha TEXT,UNIQUE(pid,name,sha))""",
        "CREATE INDEX IF NOT EXISTS photo_recent ON photo_ids(pid,n)",
        "CREATE INDEX IF NOT EXISTS photo_reverse ON photo_ids(pid,sha,name)",
        """CREATE TABLE IF NOT EXISTS photo_concepts(
        pid TEXT,sha TEXT,pixels TEXT,PRIMARY KEY(pid,sha))""",
        "CREATE INDEX IF NOT EXISTS photo_pixels ON photo_concepts(pid,pixels)",
    ):
        db.execute(sql)


def _id(value):
    need(isinstance(value, str), "请填写照片编号")
    key = normalize("NFKC", value).strip().casefold()
    need(
        re.fullmatch(r"[\w .()-]{1,64}", key)
        and ".." not in key
        and re.search(r"\w", key),
        "请填写 1–64 位照片编号，不含路径",
    )
    return key


def _concept(db, pid, sha, pixels):
    db.execute("INSERT OR IGNORE INTO photo_concepts VALUES(?,?,?)", (pid, sha, pixels))
    db.execute(
        "UPDATE photo_images SET kind='concept' WHERE pid=? AND pixels=? AND kind='original'",
        (pid, pixels),
    )


def _identity(image):
    return token([*image.size, digest(image.tobytes())])


def _derivatives(image, pixels):
    # The review view strips metadata. A full-size PNG and, on large
    # originals, the reduced anonymous preview are both known derivatives.
    yield digest(as_png(image)), pixels
    if max(image.size) > 1024:
        thumb = decode(unbox(preview(image))[1])
        yield digest(as_png(thumb)), _identity(thumb)


def mark_candidates(root, scene, records):
    """Index reviewed image bytes and sanitized copies; never expose provider mappings."""
    base = Path(root).absolute()
    project = base.parent.parent
    path = project.parent / "workspace.sqlite"
    if not (
        base.name.isdecimal()
        and base.parent.name == "art-review"
        and re.fullmatch("[a-f0-9]{32}", project.name)
        and path.is_file()
    ):
        return
    need(
        not path.is_symlink()
        and not any(p.is_symlink() for p in (base, base.parent, project)),
        "照片库链接无效",
    )
    reference = _identity(scene.reference) if scene.reference else None
    markers = set()
    for _, _, _, sha, raw in records:
        if raw is None:
            continue
        image = decode(raw)
        pixels = _identity(image)
        if pixels == reference:
            continue
        markers.add((sha, pixels))
        markers.update(_derivatives(image, pixels))
    if markers:
        with (
            closing(
                sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=8)
            ) as db,
            db,
        ):
            db.execute("BEGIN IMMEDIATE")
            _schema(db)
            for h, pixels in markers:
                _concept(db, project.name, h, pixels)


def blocked_hashes(db, pid, hashes):
    if (
        not hashes
        or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='photo_concepts'"
        ).fetchone()
    ):
        return set()
    keys = tuple(hashes)
    marks = ",".join("?" for _ in keys)
    return {
        row[0]
        for row in db.execute(
            f"""
      SELECT sha FROM photo_concepts WHERE pid=? AND sha IN ({marks})
      UNION SELECT sha FROM photo_images WHERE pid=? AND sha IN ({marks}) AND kind='concept'
      """,
            (pid, *keys, pid, *keys),
        )
    }


def _decode(body):
    need(
        set(body) == {"photos"}
        and type(body["photos"]) is list
        and 1 <= len(body["photos"]) <= 100,
        "每次导入 1–100 张照片",
    )
    packets = []
    size = 0
    for p in body["photos"]:
        need(
            type(p) is dict
            and set(p) == {"id", "kind", "image"}
            and p["kind"] in ("original", "concept"),
            "请指定照片编号、类别与图像内容",
        )
        name = _id(p["id"])
        fmt, raw = unbox(p["image"])
        size += len(raw)
        need(size <= 28 * 1024**2, "本次导入超过 28 MiB，请分批")
        image = decode(raw, fmt)
        pixels = _identity(image)
        variants = list(_derivatives(image, pixels)) if p["kind"] == "concept" else []
        packets.append(
            (name, digest(raw), pixels, p["kind"], fmt, *image.size, raw, variants)
        )
    return packets


def _insert(db, pid, packets):
    _schema(db)
    added = 0
    for name, sha, pixels, kind, fmt, w, h, raw, variants in packets:
        for h_variant, px in variants:
            _concept(db, pid, h_variant, px)
        if (
            kind == "concept"
            or db.execute(
                "SELECT 1 FROM photo_concepts WHERE pid=? AND pixels=?", (pid, pixels)
            ).fetchone()
        ):
            kind = "concept"
            _concept(db, pid, sha, pixels)
        db.execute(
            "INSERT OR IGNORE INTO photo_images VALUES(?,?,?,?,?,?,?,?)",
            (pid, sha, pixels, kind, fmt, w, h, raw),
        )
        added += db.execute(
            "INSERT OR IGNORE INTO photo_ids(pid,name,sha) VALUES(?,?,?)",
            (pid, name, sha),
        ).rowcount
    return {"added": added, "deduplicated": len(packets) - added}


def summary(db, pid):
    _schema(db)
    counts = dict(
        db.execute(
            "SELECT kind,count(*) FROM photo_images WHERE pid=? GROUP BY kind", (pid,)
        )
    )
    recent = [
        dict(r)
        for r in db.execute(
            """SELECT a.name id,a.sha sha256,b.kind,b.width,b.height FROM photo_ids a JOIN photo_images b USING(pid,sha) WHERE a.pid=? ORDER BY a.n DESC LIMIT 24""",
            (pid,),
        )
    ]
    ids = db.execute(
        "SELECT count(DISTINCT name) FROM photo_ids WHERE pid=?", (pid,)
    ).fetchone()[0]
    return {
        "originals": counts.get("original", 0),
        "concepts": counts.get("concept", 0),
        "identifiers": ids,
        "recent": recent,
        "verified": False,
    }


def lookup(db, pid, body):
    _schema(db)
    need(
        set(body) == {"wanted"}
        and type(body["wanted"]) is list
        and 1 <= len(body["wanted"]) <= 500,
        "每次查询 1–500 个编号",
    )
    wanted = [_id(i) for i in body["wanted"]]
    need(len(set(wanted)) == len(wanted), "请求编号重复")
    items = []
    matches = {}
    conflicts = []
    missing = []
    for name in wanted:
        choices = []
        concepts = []
        for sha, kind in db.execute(
            """SELECT a.sha,b.kind FROM photo_ids a JOIN photo_images b USING(pid,sha) WHERE a.pid=? AND a.name=? ORDER BY a.sha""",
            (pid, name),
        ):
            if kind == "original":
                choices.append(sha)
            else:
                concepts.append(sha)
        aliases = []
        chosen = ""
        if len(choices) == 1:
            state = "matched"
            matches[name] = chosen = choices[0]
            aliases = [
                row[0]
                for row in db.execute(
                    "SELECT name FROM photo_ids WHERE pid=? AND sha=? AND name<>? ORDER BY name LIMIT 100",
                    (pid, chosen, name),
                )
            ]
        elif choices:
            state = "conflict"
            conflicts.append(name)
        else:
            state = "concept" if concepts else "missing"
            missing.append(name)
        items.append(
            {
                "id": name,
                "state": state,
                "sha256": chosen,
                "aliases": aliases,
                "choices": choices,
                "quarantined": len(concepts),
                "concepts": concepts,
            }
        )
    return {
        "matched": matches,
        "conflicts": conflicts,
        "missing": missing,
        "items": items,
        "verified": False,
    }


def _allowed(db, sha):
    need(permission(db, sha) not in ("已撤回", "已过期"), "素材许可已撤回或过期")


def _image(db, pid, body, unique=False):
    _schema(db)
    name = _id(body.get("id"))
    sha = body.get("sha256")
    need(type(sha) is str and re.fullmatch("[a-f0-9]{64}", sha), "请指定原件摘要")
    if unique:
        matches = lookup(db, pid, {"wanted": [name]})["matched"]
        need(matches.get(name) == sha, "请先解决缺件、概念图或同号歧义，使用唯一底图")
    row = db.execute(
        "SELECT b.* FROM photo_ids a JOIN photo_images b USING(pid,sha) WHERE a.pid=? AND a.name=? AND a.sha=?",
        (pid, name, sha),
    ).fetchone()
    need(row and digest(row["raw"]) == sha, "照片与原件摘要不符")
    _allowed(db, sha)
    return row


def _original(row):
    return f"data:image/{row['fmt'].lower()};base64," + base64.b64encode(
        row["raw"]
    ).decode("ascii")


def compare(store, pid, v, body):
    fields = {"id", "sha256", "prompt", "camera", "constraints", "images", "protected"}
    need(
        fields - {"protected"} <= body.keys() <= fields,
        "请填写同一题面、编号、摘要和三张图",
    )
    images = body["images"]
    need(
        type(images) is dict and set(images) == set(PROVIDERS),
        "请同时导入三家本地候选图",
    )
    clean({k: x for k, x in body.items() if k != "images"}, 64 * 1024)
    hashes = [digest(unbox(url)[1]) for url in images.values()]
    with store.tx() as db:
        _current(db, pid, v)
        row = _image(db, pid, body, True)
        for h in hashes:
            _allowed(db, h)
    reference = _original(row)
    task = {k: x for k, x in body.items() if k not in ("id", "sha256")}
    task.update(
        task=_id(body["id"]),
        reference=reference,
        width=row["width"],
        height=row["height"],
    )
    root = store.root / pid / "art-review" / str(v)
    result = art_review.analyze(root, task)
    with store.tx() as db:
        _current(db, pid, v)
        _image(db, pid, body, True)
        for h in hashes:
            _allowed(db, h)
    return dict(result, sent=False, verified=False)


def mount(app, get_store):
    prefix = "/api/director/{pid}/{v}/photos"

    @app.get(prefix)
    def stats(pid: str, v: int):
        with get_store().tx() as db:
            _current(db, pid, v)
            return summary(db, pid)

    @app.post(prefix + "/import")
    def ingest(pid: str, v: int, body: dict):
        packets = _decode(body)
        with get_store().tx() as db:
            _current(db, pid, v)
            return _insert(db, pid, packets) | summary(db, pid)

    @app.post(prefix + "/lookup")
    def search(pid: str, v: int, body: dict):
        with get_store().tx() as db:
            _current(db, pid, v)
            return lookup(db, pid, body)

    @app.post(prefix + "/preview")
    def show(pid: str, v: int, body: dict):
        need(set(body) == {"id", "sha256"}, "需要照片编号与摘要")
        with get_store().tx() as db:
            _current(db, pid, v)
            row = _image(db, pid, body)
        return {
            "preview": preview(decode(row["raw"])),
            "kind": row["kind"],
            "width": row["width"],
            "height": row["height"],
        }

    @app.post(prefix + "/original")
    def original(pid: str, v: int, body: dict):
        need(set(body) == {"id", "sha256"}, "需要照片编号与摘要")
        with get_store().tx() as db:
            _current(db, pid, v)
            row = _image(db, pid, body, True)
        return {
            "original": _original(row),
            "sha256": row["sha"],
            "kind": row["kind"],
            "width": row["width"],
            "height": row["height"],
        }

    @app.post(prefix + "/review")
    def cards(pid: str, v: int, body: dict):
        return compare(get_store(), pid, v, body)
