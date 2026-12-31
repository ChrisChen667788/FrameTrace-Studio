"""Redacted diffs and persistent bindings for immutable endpoint IDs."""

from .catalog import endpoint
from .guard import digest, encoded, need, read_json


def diff(before, after, art, restore=None):
    return {
        "added": sorted(after.keys() - before.keys()),
        "removed": sorted(before.keys() - after.keys()),
        "changed": sorted(
            k for k in after.keys() & before.keys() if before[k] != after[k]
        ),
        "restored_from": restore,
        "art_external": art,
    }


def verify_bindings(db, additions):
    # An old project may still have an ID selected after a rollback. Never silently
    # point that ID at a different address, model, version or credential reference.
    for item in additions:
        binding = db.execute(
            "SELECT signature FROM registry_bindings WHERE endpoint=?", (item["id"],)
        ).fetchone()
        need(
            binding is None or binding[0] == digest(item),
            "旧执行端 ID 已绑定其他配置，请改用新 ID 并在工程中明确切换",
        )


def append(db, revision, event, additions, *, legacy=False):
    db.execute(
        "INSERT INTO registry_changes VALUES (?,?,?)",
        (revision, encoded(event), "legacy" if legacy else "admin"),
    )
    # Earlier snapshots may legitimately contain ID reuse. Record ambiguity
    # without inferring a binding or rewriting any of those snapshots.
    db.executemany(
        """INSERT INTO registry_bindings VALUES (?,?)
           ON CONFLICT(endpoint) DO UPDATE SET signature=''
           WHERE registry_bindings.signature != excluded.signature""",
        ((item["id"], digest(item)) for item in additions),
    )


def latest_change(db):
    return db.execute(
        "SELECT coalesce(max(revision),0) FROM registry_changes"
    ).fetchone()[0]


def isolate_conflicts(db, records):
    """Quarantine reused legacy IDs on the working copy only, never the snapshots."""
    ids = [
        ident
        for ident, item in records.items()
        if item["protocol"] not in ("binary", "builtin", "import")
    ]
    # A directory may have held many more IDs over time than are active today.
    # Bound both the query and the result to the active custom endpoints.
    for offset in range(0, len(ids), 500):
        batch = ids[offset : offset + 500]
        placeholders = ",".join("?" for _ in batch)
        bindings = dict(
            db.execute(
                f"SELECT endpoint,signature FROM registry_bindings WHERE endpoint IN ({placeholders})",
                batch,
            )
        )
        for ident in batch:
            row = records[ident]
            if bindings.get(ident) != digest(row):
                records[ident] = {**row, "enabled": False, "binding_conflict": True}


def initialize(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS registry_changes(revision INTEGER PRIMARY KEY, event BLOB NOT NULL, source TEXT NOT NULL)"
    )
    db.execute(
        "CREATE TABLE IF NOT EXISTS registry_bindings(endpoint TEXT PRIMARY KEY, signature TEXT NOT NULL)"
    )
    # Backfill only snapshots written by older builds. Keep the old tables intact.
    latest = latest_change(db)
    if not db.execute(
        "SELECT 1 FROM registry_catalog WHERE revision>?", (latest,)
    ).fetchone():
        return
    previous = {}
    for rev, raw in db.execute(
        "SELECT revision,config FROM registry_catalog WHERE revision>=? ORDER BY revision",
        (latest,),
    ):
        data = read_json(raw)
        current = {row["id"]: endpoint(row) for row in data["custom"]}
        if rev > latest:
            event = diff(previous, current, data["art_external"])
            additions = [current[key] for key in event["added"] + event["changed"]]
            append(db, rev, event, additions, legacy=True)
        previous = current


def recent(db):
    return [
        {"revision": rev, "created": created, "source": source, **read_json(raw)}
        for rev, created, raw, source in db.execute(
            """SELECT revision,created,event,source FROM registry_changes
               JOIN registry_catalog USING(revision) ORDER BY revision DESC LIMIT 20"""
        )
    ]
