"""Offline catalogue and per-project configuration. No network or secret reads on startup."""

from __future__ import annotations

import re
import sqlite3
from contextlib import closing, contextmanager
from copy import deepcopy
from pathlib import Path

from ..store import Stale
from . import history
from .catalog import (
    ACE,
    ART,
    PROFILES,
    capabilities,
    endpoint,
    local_defaults,
    public,
)
from .catalog import STEPS as STEPS
from .guard import clean, digest, encoded, need, read_json
from .policy import SCHEMA, merge, migrate, policy_defaults, resolve, restrictions


class Registry:
    def __init__(self, root):
        folder = Path(root).resolve()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._validated = None
        self.db = folder / "pipeline-registry.sqlite"
        need(not self.db.is_symlink(), "不接受链接目录文件")
        with self._tx() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS registry_catalog(revision INTEGER PRIMARY KEY, config BLOB NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS registry_projects(pid TEXT NOT NULL,revision INTEGER NOT NULL, config BLOB NOT NULL,catalog_revision INTEGER NOT NULL,created TEXT DEFAULT CURRENT_TIMESTAMP,PRIMARY KEY(pid,revision))"
            )

            history.initialize(db)

    @contextmanager
    def _tx(self, write=True):
        with closing(sqlite3.connect(self.db, timeout=5)) as db, db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db

    def _catalog(self, db, revision=None):
        row = db.execute(
            "SELECT revision,config FROM registry_catalog ORDER BY revision DESC LIMIT 1"
            if revision is None
            else "SELECT revision,config FROM registry_catalog WHERE revision=?",
            () if revision is None else (revision,),
        ).fetchone()
        if revision is None and history.latest_change(db) != (row[0] if row else 0):
            # A legacy writer has appended snapshots since this instance was
            # opened. Never advance the journal past them or trust stale IDs.
            raise Stale("检测到未核对的历史目录，请重新打开工作区后复核")
        if row:
            rev, raw = row
            cache = self._validated
            if cache is not None and raw == cache[0]:
                return rev, deepcopy(cache[1]), cache[2]
            data = read_json(raw)
        else:
            need(revision in (0, None), "目录修订不存在")
            rev, data = 0, {"custom": [], "art_external": False}
        # A previous installation could have bound the new public ID to a
        # private service. Never shadow or repoint such a historical binding.
        defaults = local_defaults()
        if db.execute(
            "SELECT 1 FROM registry_bindings WHERE endpoint=?", (ACE,)
        ).fetchone():
            defaults = [r for r in defaults if r["id"] != ACE]
        records = defaults + [endpoint(x) for x in data["custom"]]
        need(
            len(records) == len({x["id"] for x in records})
            and type(data["art_external"]) is bool,
            "服务目录损坏",
        )
        table = {r["id"]: r for r in records}
        if row:
            self._validated = (row[1], deepcopy(table), data["art_external"])
        return rev, table, data["art_external"]

    def _effective_catalog(self, db):
        # Bindings may change after a legacy migration even if the latest
        # snapshot is byte-identical to the cached one.
        rev, records, art = self._catalog(db)
        history.isolate_conflicts(db, records)
        return rev, records, art

    def catalog(self):
        with self._tx(False) as db:
            rev, items, art = self._effective_catalog(db)
            changes = history.recent(db)
        return {
            "revision": rev,
            "capabilities": capabilities(),
            "changes": changes,
            "endpoints": [public(row) for row in items.values()],
            "versions": [
                {"id": k, "version": x["version"], "model": x["model"]}
                for k, x in items.items()
            ],
            "art_external": art,
            "sent": False,
        }

    def install(
        self,
        rows,
        *,
        revision,
        art_external=None,
        restore=None,
        check_only=False,
        expected_digest=None,
    ):
        """Administrator-only. Add endpoints atomically. Existing IDs must not be shadowed."""
        need(type(rows) is list and len(rows) <= 1000, "目录导入批次过大")
        need(type(revision) is int and revision >= 0, "请指定当前目录版本")
        need(art_external is None or type(art_external) is bool, "美术许可值无效")
        need(type(check_only) is bool, "请选择校验或写入")
        with self._tx(not check_only) as db:
            rev, table, art = self._catalog(db)
            previous = dict(table)
            if rev != revision:
                raise Stale("服务目录已改变，请重新预览")
            if restore is not None:
                need(
                    type(restore) is int
                    and 0 <= restore < revision
                    and not rows
                    and art_external is None,
                    "无效的恢复请求",
                )
                _, table, _ = self._catalog(db, restore)
                art = False
            for item in rows:
                row = endpoint(item)
                need(row["id"] != ACE and row["id"] not in table, "执行端 ID 重复")
                table[row["id"]] = row
            if art_external is not None:
                art = art_external
            custom = [
                x
                for x in table.values()
                if x["protocol"] not in {"binary", "builtin", "import"}
            ]
            data = encoded({"custom": custom, "art_external": art})
            need(len(custom) <= 1000 and len(data) <= 2 * 1024 * 1024, "服务目录超限")
            event = history.diff(previous, table, art, restore)
            additions = [table[k] for k in event["added"] + event["changed"]]
            history.verify_bindings(db, additions)
            signature = digest(read_json(data))
            if expected_digest is not None and signature != expected_digest:
                raise Stale("目录内容与预检不一致，请重新预览")
            if not check_only:
                db.execute(
                    "INSERT INTO registry_catalog(revision,config) VALUES(?,?)",
                    (rev + 1, data),
                )
                history.append(db, rev + 1, event, additions)
            return {
                "revision": rev if check_only else rev + 1,
                "check_only": check_only,
                "count": len(table),
                "digest": signature,
                "sent": False,
                **event,
            }

    @staticmethod
    def _project(db, pid):
        need(
            type(pid) is str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", pid),
            "工程编号无效",
        )
        row = db.execute(
            "SELECT revision,config FROM registry_projects WHERE pid=? ORDER BY revision DESC LIMIT 1",
            (pid,),
        ).fetchone()
        return (row[0], read_json(row[1])) if row else (0, policy_defaults())

    def _read(self, pid, body, save):
        need(type(body) is dict, "项目配置须为对象")
        clean(body, 65536)
        patch = dict(body)
        expected = patch.pop("revision", None)
        expected_catalog = patch.pop("catalog_revision", None)
        task = patch.pop("task", None)
        instruction = patch.pop("instruction", "")
        need(not save or (task is None and not instruction), "任务级覆盖不能写入项目")
        imported = "import" in patch
        if imported:
            need(len(patch) == 1, "导入不可混用其他设置")
            patch = migrate(patch["import"])
        with self._tx(save) as db:
            rev, current = self._project(db, pid)
            catalog_revision, records, art = self._effective_catalog(db)
            if (save or expected is not None) and (
                type(expected) is not int or expected != rev
            ):
                raise Stale("工程配置已变更，请重新读取")
            if expected_catalog is not None and (
                type(expected_catalog) is not int
                or expected_catalog != catalog_revision
            ):
                raise Stale("目录已变更，请重新读取")
            if imported:
                config = merge(policy_defaults(), patch, records)
                if rev:
                    need(
                        PROFILES[config["profile"]] <= PROFILES[current["profile"]],
                        "导入不能扩大部署范围，请先在工程中明确选择",
                    )
                    for key in ("constraints", "disabled"):
                        config[key] = sorted(set(config[key]) | set(current[key]))
            else:
                config = merge(current, patch, records) if patch else current
            if save:
                for k, ids in config["selections"].items():
                    need(
                        all(i in records and k in records[i]["steps"] for i in ids),
                        "执行端已卸载，请明确替换",
                    )
                    need(
                        not any(records[i].get("binding_conflict") for i in ids),
                        "执行端 ID 存在历史绑定冲突，请明确切换到其他执行端",
                    )
                rev += 1
            result = resolve(
                pid,
                rev,
                config,
                records,
                catalog_revision,
                art,
                task=task,
                instruction=instruction,
            )
            if save:
                db.execute(
                    "INSERT INTO registry_projects(pid,revision,config,catalog_revision) VALUES (?,?,?,?)",
                    (pid, rev, encoded(config), catalog_revision),
                )
            return result

    def view(self, pid):
        return self._read(pid, {}, False)

    def preview(self, pid, body):
        return self._read(pid, body, False)

    def save(self, pid, body):
        return self._read(pid, body, True)

    def export(self, pid):
        with self._tx(False) as db:
            _, config = self._project(db, pid)
        return {"schema": SCHEMA, "project": config}

    def authorize_art(self, pid, *, fingerprint, approved, scope, instruction=""):
        need(approved is True and scope == "image", "需单独批准本次图像外发")
        clean(instruction, 65536)
        item = self.view(pid)
        if item["fingerprint"] != fingerprint:
            raise Stale("工程或服务目录已改变，请重新预览")
        need(item["art_dispatch"]["allowed"], item["art_dispatch"]["reason"])
        need(
            not restrictions(instruction)
            & {"no_network", "no_external", "no_object_change"},
            "任务禁止外发或修改主体",
        )
        return list(ART)

    def retry(self, pid, stage, *, instruction="", task=None, confirmed_local=None):
        """Only suggest a local replacement after explicit confirmation. Never dispatch."""
        view = self.preview(pid, {"task": task, "instruction": instruction})
        row = next((s for s in view["steps"] if s["id"] == stage), None)
        need(row is not None, "工序未登记")
        if confirmed_local is None:
            return row
        need(stage != "still" and row["status"] != "skipped", "不能降级此工序")
        allowed = next(
            (
                x
                for x in row["choices"]
                if x["id"] == confirmed_local
                and x["enabled"]
                and x["zone"] == "machine"
                and x["protocol"] in {"import", "builtin", "binary"}
            ),
            None,
        )
        need(allowed, "本地回退不可用或被禁用")
        return {
            **row,
            "selected": [confirmed_local],
            "status": "planned",
            "reason": "已确认本地回退",
            "outbound": [],
            "transfers": [
                {
                    "connection": allowed["id"],
                    "zone": "machine",
                    "transport": "process",
                    "requires_auth": False,
                    "approval_required": False,
                }
            ],
            "approval_required": False,
        }

    def _selected(self, pid, stage, ident, fingerprint, instruction):
        """Resolve at use time. Never accept addresses or auth references from clients."""
        from .catalog import label

        need(label(stage) and label(ident), "未登记的能力或服务")
        with self._tx(False) as db:
            revision, config = self._project(db, pid)
            n, records, approval = self._effective_catalog(db)
            view = resolve(pid, revision, config, records, n, approval)
            if view["fingerprint"] != fingerprint:
                raise Stale("运行前配置已变化，需重新预览")
            fresh = resolve(
                pid, revision, config, records, n, approval, instruction=instruction
            )
            step = next((s for s in fresh["steps"] if s["id"] == stage), None)
            need(
                step and step["status"] == "planned" and ident in step["selected"],
                "该执行端未选中或已受限",
            )
            return records[ident]

    def probe(self, pid, stage, ident, *, fingerprint, approved, instruction=""):
        from .adapters import probe_service

        need(approved is True, "需单独同意服务探测")
        row = self._selected(pid, stage, ident, fingerprint, instruction)
        return {
            **probe_service(row),
            "id": ident,
            "generation_verified": False,
            "billable_order": False,
        }

    def mount(
        self, pid, stage, ident, *, fingerprint, broker, approved, instruction=""
    ):
        """Trusted local operator only. Never serialize the result to project files or UI."""
        need(approved is True, "需单独同意本次凭据挂载")
        row = self._selected(pid, stage, ident, fingerprint, instruction)
        return broker.mount(pid, stage, row)
