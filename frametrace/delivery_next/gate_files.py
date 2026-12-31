"""Offline completeness scan. No signing, publishing, or reference generation."""

from __future__ import annotations

import argparse
import hashlib
import os
import stat
import sys
from pathlib import Path

from ..pipeline_registry.guard import MAX_BODY, digest, encoded, need, read_json
from ..runtime_next.common import fields, name, vector
from . import gate
from .lineage import checksum

FORMAT = "ft-independent-comparison/1"


def _stamp(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


class _Snapshot:
    """Bound the read set. Do not follow symlinks or accept a changing original."""

    def __init__(self):
        self.stamps = {}

    def folder(self, path):
        path = Path(path)
        st = path.lstat()
        need(stat.S_ISDIR(st.st_mode), "目录不可用或是链接")
        self.stamps[path] = _stamp(st)
        return path

    def read(self, path, *, document=False, allow_empty=False):
        st = path.lstat()
        need(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "只读取普通、无链接文件")
        need(allow_empty or st.st_size > 0, "文件为空")
        before = _stamp(st)
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_BINARY", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as stream:
            need(_stamp(os.fstat(stream.fileno())) == before, "原件已改变")
            if document:
                need(st.st_size <= MAX_BODY, "清单过大")
                result = stream.read(MAX_BODY + 1)
            else:
                result = hashlib.file_digest(stream, "sha256").hexdigest()
            need(_stamp(os.fstat(stream.fileno())) == before, "读取期间文件已改变")
        self.stamps[path] = before
        return result

    def recheck(self):
        need(
            all(_stamp(p.lstat()) == stamp for p, stamp in self.stamps.items()),
            "核验期间目录或文件已变化，请重试",
        )


def _build(root, snapshot):
    items = {}
    pending = [root]
    visited = 0
    while pending:
        directory = snapshot.folder(pending.pop())
        for entry in directory.iterdir():
            visited += 1
            need(visited <= 32768, "请只选本次候选构建目录")
            if stat.S_ISDIR(entry.lstat().st_mode):
                pending.append(entry)
            else:
                items[entry.relative_to(root).as_posix()] = snapshot.read(
                    entry, allow_empty=True
                )
    need(items, "候选构建目录为空")
    return digest(["ft-build-files/1", items]), len(items)


def _subject(scope, row):
    return digest([*scope, row["group"], row["item"], row.get("device")])


def _bindings(table, scope):
    """References contain no status. Gate validates legal keys and device separation."""
    fields(table, "schema project build catalog records incidents")
    need(table["schema"] == FORMAT, "独立对照表格式不符")
    rows = vector(table["records"], 1500)
    for row in rows:
        fields(row, "group item proof", ["device"])
    doc = {k: table[k] for k in ("project", "build", "catalog", "incidents")}
    doc["records"] = [
        {**row, "status": "reported", "build": table["build"]} for row in rows
    ]
    gate.inspect(doc)
    _unique(doc)
    need(
        tuple(doc[k] for k in ("project", "build", "catalog")) == scope,
        "对照表项目、构建或受控清单不符",
    )
    return {_subject(scope, row): row["proof"] for row in rows}


def _unique(doc):
    proofs = [r["proof"] for r in doc["records"] + doc["incidents"]]
    need(len(proofs) == len(set(proofs)), "事件与各证据位须使用独立原件")


def _proof(snapshot, source, pin, errors):
    path = source / "proofs"
    try:
        if path not in snapshot.stamps:
            snapshot.folder(path)
        actual = snapshot.read(path / (pin + ".proof"))
    except FileNotFoundError:
        errors.append("缺少本地原件")
        return None
    except (OSError, ValueError):
        errors.append("原件为空、链接、不可读或已变化")
        return None
    if actual != pin:
        errors.append("本地原件摘要不符")
    return actual


def audit(build_root, project, *, source=None, reference=None, expected=None):
    need((reference is None) == (expected is None), "对照表和独立外部指纹须同时提供")
    snapshot = _Snapshot()
    root = Path(build_root)
    build, count = _build(root, snapshot)
    groups, catalog = gate.requirements()
    scope = (name(project), build, catalog)
    context = {"project": project, "build": build, "catalog": catalog}
    inventory_pin = None
    if source is None:
        doc = {**context, "records": [], "incidents": []}
    else:
        source = snapshot.folder(source)
        need(
            not source.resolve().is_relative_to(root.resolve())
            and not root.resolve().is_relative_to(source.resolve()),
            "请分开构建与证据目录",
        )
        raw = snapshot.read(source / "inventory.json", document=True)
        inventory_pin = hashlib.sha256(raw).hexdigest()
        doc = read_json(raw)
    gate.inspect(doc)
    _unique(doc)
    need(doc["project"] == project, "提交清单属于其他项目")
    issues = []
    if doc["build"] != build:
        issues.append("提交清单构建指纹不符")
    if doc["catalog"] != catalog:
        issues.append("提交清单目录版本不符")
    refs, external = {}, set()
    if reference is None:
        issues.append("未提供独立对照表和外部指纹")
    else:
        path = Path(reference)
        need(
            not any(
                path.resolve().is_relative_to(folder.resolve())
                for folder in (root, source)
                if folder is not None
            ),
            "独立对照表应另行保管",
        )
        raw = snapshot.read(path, document=True)
        need(
            hashlib.sha256(raw).hexdigest() == checksum(expected),
            "独立对照表外部指纹不符",
        )
        table = read_json(raw)
        refs = _bindings(table, scope)
        external = {(r["kind"], r["proof"]) for r in table["incidents"]}

    by_key = {(r["group"], r["item"]): r for r in doc["records"]}
    rows = []
    matched = set()
    for group, keys in groups.items():
        for key in keys:
            claim = by_key.get((group, key))
            reasons = issues.copy()
            actual = None
            reference_pin = None
            if claim is None:
                reasons.append("未提交此项")
            else:
                if claim["status"] != "reported":
                    reasons.append(
                        {
                            "withdrawn": "已撤回",
                            "failed": "检查失败",
                            "pending": "待复核",
                        }[claim["status"]]
                    )
                if claim["build"] != build:
                    reasons.append("该项来自其他构建")
                subject = _subject(scope, claim)
                reference_pin = refs.get(subject)
                if reference is not None:
                    if reference_pin is None:
                        reasons.append("无对应项目、设备与证据位对照")
                    elif reference_pin != claim["proof"]:
                        reasons.append("对照表原件摘要不符")
                actual = _proof(snapshot, source, claim["proof"], reasons)
                if not reasons:
                    matched.add((subject, actual))
            rows.append(
                {
                    "group": group,
                    "item": key,
                    "reported_sha256": claim["proof"] if claim else None,
                    "reference_sha256": reference_pin,
                    "observed_sha256": actual,
                    "reasons": reasons,
                }
            )

    # Dropping an incident from the submission cannot clear an independent hold.
    declared = {(r["kind"], r["proof"]) for r in doc["incidents"]}
    incidents = []
    for kind, pin in sorted(declared | external):
        reasons = ["未结事件仍阻断发行", *issues]
        if (kind, pin) not in declared:
            reasons.append("提交清单漏报事件")
        if reference is not None and (kind, pin) not in external:
            reasons.append("独立对照表未匹配此事件")
        actual = _proof(snapshot, source, pin, reasons) if source is not None else None
        if source is None:
            reasons.append("缺少本地原件")
        incidents.append(
            {"kind": kind, "proof": pin, "observed_sha256": actual, "reasons": reasons}
        )
    snapshot.recheck()
    merged = {
        **doc,
        "incidents": [{"kind": r["kind"], "proof": r["proof"]} for r in incidents],
    }
    result = gate.inspect(
        merged,
        verify=(lambda subject, proof: (subject, proof) in matched)
        if reference is not None
        else None,
    )
    need(result["verified_total"] == len(matched), "离线核对计数不一致")
    return {
        **result,
        **context,
        "scope": "离线原件完整性核对，不代表独立验收或发行批准",
        "build_files": count,
        "inventory_sha256": inventory_pin,
        "comparison_sha256": expected,
        "reference_pinned": reference is not None,
        "issues": [*issues, *result["issues"]],
        "slots": rows,
        "incidents": incidents,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="检查受控原件与独立对照，仅输出本机缺口，不签收、不推送"
    )
    parser.add_argument("--build-root", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument(
        "--source", type=Path, help="含 inventory.json 和 proofs 的独立目录"
    )
    parser.add_argument("--reference", type=Path, help="独立核对方另行保管的对照表")
    parser.add_argument("--expected", help="从独立渠道获得的对照表文件 SHA-256")
    try:
        result = audit(**vars(parser.parse_args(argv)))
        print(encoded(result).decode("utf-8"))
        return 3 if result["state"] == "blocked" else 0
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
        OverflowError,
    ) as exc:
        print(
            str(exc)
            if type(exc) is ValueError
            else "输入文件或字段无效，请检查目录与证据表",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
