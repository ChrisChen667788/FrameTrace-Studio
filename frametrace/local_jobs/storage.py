"""Project-local storage. The owner initializes an empty root and chooses trusted mount points."""

import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from ..pipeline_registry.guard import need

AREAS = ("models", "cache", "output", "objects")
SCHEMA = """
CREATE TABLE batches(
 id TEXT PRIMARY KEY, series TEXT, due INTEGER, zone TEXT, lane TEXT, kind TEXT,
 spec TEXT, state TEXT, revoked INTEGER DEFAULT 0, clocks TEXT, revision INTEGER, prefs TEXT,
 UNIQUE(series,due));
CREATE TABLE deps(batch TEXT, parent TEXT, PRIMARY KEY(batch, parent));
CREATE TABLE parts(
 batch TEXT, step TEXT, idx INTEGER, state TEXT DEFAULT 'pending',
 node TEXT, token TEXT UNIQUE, until REAL, tries INTEGER DEFAULT 0,
 content TEXT, size INTEGER, elapsed REAL, PRIMARY KEY(batch,step,idx));
CREATE INDEX available ON parts(state,until,batch);
CREATE TABLE history(seq INTEGER PRIMARY KEY, batch TEXT, step TEXT, idx INTEGER,
 event TEXT, node TEXT, at REAL, fault TEXT, detail TEXT);
CREATE TABLE receipts(batch TEXT, idx INTEGER, content TEXT, expires INTEGER, scope TEXT,
 PRIMARY KEY(batch,idx,scope));
CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);
"""


def initialize(root, **locations):
    root = Path(root).resolve()
    need(root.parent.is_dir() and not root.exists(), "使用现有父目录下的全新工程路径")
    need(set(locations) <= set(AREAS), "未知目录")
    for path in locations.values():
        need(Path(path).is_dir(), "请先挂载外部目录")
    uid = uuid4().hex
    root.mkdir(mode=0o700)
    entries = {}
    for key in AREAS:
        path = (
            (Path(locations[key]).resolve() / f"ft-{uid}-{key}")
            if key in locations
            else root / key
        )
        path.mkdir(mode=0o700)
        (path / ".project").write_text(uid)
        entries[key] = [str(path), path.stat().st_ino]
    db = sqlite3.connect(root / "tasks.db")
    try:
        db.executescript(SCHEMA)
        with db:
            db.executemany(
                "INSERT INTO settings VALUES(?,?)",
                [
                    ("areas", json.dumps(entries)),
                    ("uid", uid),
                    ("diagnostic", "enabled"),
                ],
            )
    finally:
        db.close()
    return {"project": uid, "areas": list(entries)}


@contextmanager
def atomic(db):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def sha(data):
    return hashlib.sha256(data).hexdigest()


def verify(path, expected):
    need(path.is_file() and not path.is_symlink(), "文件缺失或链接已变化")
    with path.open("rb") as f:
        need(hashlib.file_digest(f, "sha256").hexdigest() == expected, "内容摘要已变化")
    return path


class Store:
    def __init__(self, root):
        path = Path(root).resolve() / "tasks.db"
        need(path.is_file() and not path.is_symlink(), "未初始化的项目")
        self.db = sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=20
        )
        self.db.row_factory = sqlite3.Row
        settings = dict(self.db.execute("SELECT * FROM settings"))
        self.uid = settings["uid"]
        self.areas = json.loads(settings["areas"])

    def close(self):
        self.db.close()

    def directory(self, key, reserve=0):
        path, inode = self.areas[key]
        path = Path(path)
        tag = path / ".project"
        if (
            not path.is_dir()
            or path.resolve() != path
            or path.stat().st_ino != inode
            or not tag.is_file()
            or tag.is_symlink()
            or tag.read_text() != self.uid
        ):
            raise FileNotFoundError("项目卷已离线或被替换")
        if reserve:
            if not path.stat().st_mode & 0o222 or not os.access(path, os.W_OK):
                raise PermissionError("只读卷")
            if shutil.disk_usage(path).free < reserve + (8 << 20):
                raise OSError(28, "项目卷可用容量不足")
        return path

    def read(self, key, digest, suffix=""):
        return verify(self.directory(key) / (digest + suffix), digest)

    def write(self, key, data, suffix=""):
        root = self.directory(key, len(data))
        digest = sha(data)
        target = root / (digest + suffix)
        if target.exists():
            verify(target, digest)
            return digest
        with NamedTemporaryFile(dir=root, delete=False) as f:
            tmp = Path(f.name)
            try:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
                self.directory(key)
                try:
                    os.link(tmp, target)
                except FileExistsError:
                    verify(target, digest)
            finally:
                tmp.unlink(missing_ok=True)
        return digest
