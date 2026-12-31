"""Offline delivery receipts. Only an independently retained head detects rollback."""

from __future__ import annotations

import argparse
import os
import sqlite3
import stat
import sys
import tempfile
from contextlib import closing
from hashlib import file_digest
from pathlib import Path

from ..pipeline_registry.guard import digest, encoded, need, read_json
from ..runtime_next.common import fields, name, number, outcome
from . import lineage

PARTS = (*lineage.DEPENDENCIES, "archive")
FORMAT = "ft-trace/1"
LIMIT = 4096


def _directory(path):
    need(not path.is_symlink() and path.is_dir(), "缺少独立的原件目录，不能使用链接")
    return path


def _stamp(info):
    need(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size > 0,
        "仅支持非空普通文件，不能使用硬链接",
    )
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _read(path, *, receipt=False):
    before = _stamp(path.lstat())
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_BINARY", 0)
    )
    with os.fdopen(os.open(path, flags), "rb") as stream:
        need(before == _stamp(os.fstat(stream.fileno())), "读取前文件已变化")
        value = (
            stream.read(LIMIT + 1)
            if receipt
            else file_digest(stream, "sha256").hexdigest()
        )
        need(
            before == _stamp(os.fstat(stream.fileno())) == _stamp(path.lstat()),
            "读取时文件已变化",
        )
    return value


def _snapshot(folder, revision):
    # Keep original filenames and content out of receipts. Permit normal extensions.
    source = _directory(folder / f"R{revision}")
    paths = {}
    for path in source.iterdir():
        key = path.name.partition(".")[0]
        if key in PARTS:
            need(key not in paths, "原件类型重复")
            paths[key] = path
    need(
        paths.keys() == set(PARTS), "需模型、技能、材料、构建、账单、许可、原归档各一份"
    )
    snap = {"revision": revision, **{k: _read(paths[k]) for k in PARTS}}
    names = digest({k: paths[k].name for k in PARTS})
    return snap, names


def _proof(folder, event):
    return _read(_directory(folder / "events") / (name(event) + ".proof"))


def _history(folder, project, head):
    receipts = folder / "receipts"
    need(not receipts.is_symlink(), "拒绝链接账本")
    files = sorted(_directory(receipts).iterdir()) if receipts.exists() else []
    need(len(files) <= 1280, "回执数超过本工具范围")
    previous = "new"
    versions = []
    names = []
    events = []
    known = set()
    for i, path in enumerate(files, 1):
        need(path.name == f"{i:06}.json", "回执不连续")
        raw = _read(path, receipt=True)
        row = fields(read_json(raw, limit=LIMIT), "schema project previous kind data")
        need(
            encoded(row) + b"\n" == raw
            and row["schema"] == FORMAT
            and row["project"] == project
            and row["previous"] == previous,
            "项目或回执链不一致",
        )
        previous = digest(row)
        if row["kind"] == "version":
            data = fields(row["data"], "snapshot names")
            snap = fields(data["snapshot"], "revision " + " ".join(PARTS))
            need(number(snap["revision"], 1) == len(versions) + 1, "修订不连续")
            versions.append(snap)
            names.append(lineage.checksum(data["names"]))
        else:
            need(row["kind"] == "event", "未知事件类型")
            event = fields(row["data"], "project revision subject event cause proof")
            key = name(event["event"])
            need(
                key not in known
                and number(event["revision"], 1) <= len(versions)
                and name(event["cause"]) in lineage.CAUSES,
                "事件重复或顺序错误",
            )
            known.add(key)
            events.append(event)
    need(previous == head, "账本与外部保存的最新摘要不一致")
    return receipts, versions, names, events


def _append(folder, receipts, entry, index):
    # Atomic, create-only publication of one local receipt. Two competing writers
    # can never replace the same slot. Temporary files stay outside the ledger.
    receipts.mkdir(mode=0o700, exist_ok=True)
    _directory(receipts)
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(encoded(entry) + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.link(temp, receipts / f"{index:06}.json")
        finally:
            temp.unlink(missing_ok=True)


def trace(
    root, project, revision, action, *, head=None, binding=None, event=None, cause=None
):
    """Use a separate folder for each project. Never consume or produce a signature."""
    folder = _directory(_directory(Path(root)) / name(project))
    revision = number(revision, 1, 256)
    need(action in ("fingerprint", "record", "inspect", "event"), "未知操作")
    if action == "fingerprint":
        snap, _ = _snapshot(folder, revision)
        return outcome(
            "本机原件指纹",
            project=project,
            revision=revision,
            origin=snap,
            binding=digest([project, snap]),
            issuable=False,
            published=False,
            recorded=False,
        )
    lineage.checksum(binding)
    receipts, versions, names, events = _history(folder, project, head)
    entry = None
    affected = []
    if action == "record":
        need(revision == len(versions) + 1, "只能依次追加新修订")
        snap, keys = _snapshot(folder, revision)
        need(digest([project, snap]) == binding, "原件已变或与项目修订不符")
        versions.append(snap)
        entry = {"kind": "version", "data": {"snapshot": snap, "names": keys}}
    else:
        need(
            revision <= len(versions)
            and digest([project, versions[revision - 1]]) == binding,
            "请提供该项目原始修订的绑定摘要",
        )
        if action == "inspect":
            snap, keys = _snapshot(folder, revision)
            need(
                snap == versions[revision - 1] and keys == names[revision - 1],
                "原件内容或名称与登记时不符",
            )
        else:
            need(name(cause) in lineage.CAUSES, "事件类型未知")
            key = name(event)
            need(not any(e["event"] == key for e in events), "事件编号已存在")
            proof = _proof(folder, key)
            receipt = {
                "project": project,
                "revision": revision,
                "event": key,
                "subject": binding,
                "cause": cause,
                "proof": proof,
            }
            events.append(receipt)
            entry = {"kind": "event", "data": receipt}
            component = lineage.CAUSES[cause]
            affected = [
                s["revision"]
                for s in versions
                if s[component] == versions[revision - 1][component]
            ]
    for e in events:
        need(e["proof"] == _proof(folder, e["event"]), "原始事件证明已变化")
    # Rebuild in RAM: even checking an old revision never opens the on-disk
    # source for writing. Semantics and propagation come from the product ledger.
    with closing(sqlite3.connect(":memory:")) as db:
        result = lineage.track(
            db,
            {
                "project": project,
                "versions": versions,
                "events": events,
                "inspect": revision,
                "claim": binding,
            },
        )
    if entry:
        entry.update(schema=FORMAT, project=project, previous=head)
        _append(folder, receipts, entry, len(versions) + len(events))
        head = digest(entry)
    return result | {
        "project": project,
        "head": head,
        "recorded": bool(entry),
        "published": False,
        "originals_checked": action != "event",
        "event_affected_revisions": affected,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="镜证本机交付回查。只核对原件和变更，不签收或发布。"
    )
    parser.add_argument("action", choices=("fingerprint", "record", "inspect", "event"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision", required=True, type=int)
    parser.add_argument("--head", help="上一回执的 head。首次登记用 new")
    parser.add_argument("--binding", help="原始修订绑定摘要")
    parser.add_argument("--event", help="独立事件代号")
    parser.add_argument("--cause", choices=sorted(lineage.CAUSES))
    args = parser.parse_args(argv)
    try:
        need(
            args.action == "event" or (args.event is None and args.cause is None),
            "只有事件操作可传事件和原因",
        )
        need(
            args.action != "fingerprint"
            or (args.head is None and args.binding is None),
            "指纹模式不校验账本，请使用 inspect 回查",
        )
        result = trace(**vars(args))
        print(encoded(result).decode("utf-8"))
        return 3 if result["state"] == "blocked" else 0
    except (OSError, sqlite3.Error):
        print(
            "原件或回执不可读、缺失或已被其他写入占用，请回查本机目录", file=sys.stderr
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
