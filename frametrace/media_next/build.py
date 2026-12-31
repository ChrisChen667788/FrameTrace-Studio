"""Layer signatures and atomic staging, local evidence only."""

import json
import sqlite3
from html import escape

from ..advisor.datafilm import check, choice, code, digest, index, integer, rows, text
from ..power_review.common import artifact, binary, fields, pixels, png, sha256

LAYERS = {
    "knowledge": ("fact", "source"),
    "model": ("model", "mask", "engine", "samples"),
    "camera": ("camera", "window"),
    "voice": ("line", "audio", "words"),
    "captions": ("font", "template", "words", "line"),
}
EDGES = {"camera": ("model",), "voice": ("knowledge",), "captions": ("knowledge",)}
INPUTS = set().union(*LAYERS.values())
TRACK = {
    "captions": "knowledge",
    "knowledge": "knowledge",
    "voice": "voice",
    "camera": "camera",
    "model": "model",
}


class Staging:
    """Concurrent local workers may stage drafts, only current revisions can publish."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS refs(channel TEXT PRIMARY KEY,pending TEXT,current TEXT);
        CREATE TABLE IF NOT EXISTS drafts(channel TEXT,rev TEXT,blob BLOB,hash TEXT,PRIMARY KEY(channel,rev));
        CREATE TABLE IF NOT EXISTS late(channel TEXT,rev TEXT,hash TEXT,body BLOB);
        """)

    def start(self, channel, rev):
        choice(channel, ("preview", "master"))
        with self.db:
            self.db.execute(
                "INSERT INTO refs(channel,pending) VALUES (?,?) ON CONFLICT(channel) DO UPDATE SET pending=excluded.pending",
                (channel, code(rev)),
            )

    def stage(self, channel, rev, data):
        sig = sha256(data)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute(
                "SELECT pending FROM refs WHERE channel=?", (channel,)
            ).fetchone()
            prior = self.db.execute(
                "SELECT hash FROM drafts WHERE channel=? AND rev=?", (channel, rev)
            ).fetchone()
            if row != (rev,) or (prior and prior != (sig,)):
                self.db.execute(
                    "INSERT INTO late VALUES(?,?,?,?)", (channel, rev, sig, data)
                )
                return False
            self.db.execute(
                "INSERT OR IGNORE INTO drafts VALUES (?,?,?,?)",
                (channel, rev, data, sig),
            )
            return True

    def publish(self, channel, rev, expected):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            obj = self.read(channel, rev)
            check(sha256(obj) == expected, "成品校验失败")
            check(
                self.db.execute(
                    "UPDATE refs SET current=?,pending=NULL WHERE channel=? AND pending=?",
                    (rev, channel, rev),
                ).rowcount,
                "已过期",
            )

    def read(self, channel, rev=None):
        if rev is None:
            rev = self.db.execute(
                "SELECT current FROM refs WHERE channel=?", (channel,)
            ).fetchone()[0]
        row = self.db.execute(
            "SELECT blob,hash FROM drafts WHERE channel=? AND rev=?", (channel, rev)
        ).fetchone()
        check(row and row[1] == sha256(row[0]), "草稿尚未提交或已损坏")
        return row[0]


def materialize(shot, cache):
    fields(shot, "id " + " ".join(sorted(INPUTS)))
    for field in INPUTS:
        text(shot[field], 300)
    keys = {}
    for layer, fields_used in LAYERS.items():
        recipe = {
            "layer": layer,
            "inputs": {k: shot[k] for k in fields_used},
            "deps": {name: keys[name] for name in EDGES.get(layer, ())},
        }
        sig = keys[layer] = digest(recipe)
        if sig not in cache:
            cache[sig] = json.dumps(
                recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=False
            ).encode()
    return keys


def increment(d):
    old = index(d["before"], hi=100)
    new = index(d["after"], hi=100)
    rights = d["rights"]
    actor = code(d["actor"])
    locks = {code(v) for v in rows(d["locks"], lo=0)}
    check(locks <= set(old), "未知锁定镜号")
    check(set(rights) == set(TRACK.values()), "四层授权不完整")
    cache = {}
    prior = {k: materialize(shot, cache) for k, shot in old.items()}
    next_keys = {k: materialize(shot, cache) for k, shot in new.items()}
    issues = []
    changed = {}
    hidden = []
    for k in sorted(set(old) | set(new)):
        layers = [
            name
            for name in LAYERS
            if prior.get(k, {}).get(name) != next_keys.get(k, {}).get(name)
        ]
        if not layers:
            continue
        if k in locks:
            issues.append(k + " 已锁定")
        for layer in layers:
            gate = rights[TRACK[layer]]
            if actor not in rows(gate["read"], 0):
                hidden.append([k, layer])
                issues.append(k + " 不可读 " + layer)
            elif actor not in rows(gate["write"], 0):
                issues.append(k + " 禁止写入 " + layer)
        changed[k] = layers
    cold = {}
    reconstructed = {k: materialize(shot, cold) for k, shot in new.items()}
    check(
        reconstructed == next_keys and all(cache[k] == v for k, v in cold.items()),
        "冷建不一致",
    )
    active = prior if issues else next_keys
    readable = {
        k: {
            name: sig
            for name, sig in layers.items()
            if actor in rows(rights[TRACK[name]]["read"], 0)
        }
        for k, layers in active.items()
    }
    version = digest(active)
    files = [
        artifact(
            "cache-index.json", "application/json", json.dumps(readable, sort_keys=True)
        )
    ]
    return {
        "issues": issues,
        "revision": version,
        "before": digest(prior),
        "changed": changed,
        "hidden": hidden,
        "reused": [k for k in new if k not in changed],
        "cold_matches": True,
        "active": readable,
        "artifacts": files,
    }


def render_card(shot):
    """Rebuild one self-contained editable SVG from local plate and source text."""
    import base64

    source = pixels(binary(shot["plate"]))
    clean = base64.b64encode(png(source)).decode()
    label = escape(text(shot["caption"], 60))
    page = integer(shot["page"], 1)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720">'
        '<rect width="1280" height="720" fill="#142334"/>'
        f'<image x="32" y="32" width="1216" height="540" href="data:image/png;base64,{clean}"/>'
        f'<text x="36" y="646" font-size="30" fill="#edf4fa" textLength="{min(1120, len(label) * 28)}" lengthAdjust="spacingAndGlyphs">{label}</text>'
        f'<text x="36" y="690" font-size="22" fill="#81daca">p. {page}</text></svg>'
    ).encode()
