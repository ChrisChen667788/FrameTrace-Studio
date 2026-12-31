"""Offline, read-only project and endpoint migration review.

CLI output is a redacted report, never an installation, a probe, or an
approval token. The original byte strings are retained only in process for
callers that need to check or reverify signed source material.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from ..advisor.router import task_hash
from .catalog import ALIAS, endpoint, local_defaults
from .guard import MAX_BODY, clean, digest, encoded, need, normalized, read_json
from .policy import SCHEMA, merge, migrate, policy_defaults, resolve

PROJECT_LIMIT = 65536
TASK_LIMIT = 1400 * 4 + 3


@dataclass(frozen=True)
class Sources:
    project: bytes = field(repr=False)
    endpoints: bytes = field(default=b"[]", repr=False)
    task: bytes | None = field(default=None, repr=False)
    aliases: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Review:
    original: Sources = field(repr=False)
    canonical_project: bytes = field(repr=False)
    canonical_endpoints: bytes = field(repr=False)
    report: dict


def _catalog(raw):
    rows = read_json(raw)
    need(type(rows) is list and len(rows) <= 1000, "请提供执行端 JSON 数组")
    custom = {}
    for item in rows:
        row = endpoint(item)
        need(row["id"] not in custom, "执行端 ID 重复")
        custom[row["id"]] = row
    # Match the storage envelope and limits of Registry.install.
    need(
        len(encoded({"custom": list(custom.values()), "art_external": False}))
        <= MAX_BODY,
        "服务目录超限",
    )
    return custom


def _task(raw):
    if raw is None:
        return "", None
    need(type(raw) is bytes and len(raw) <= TASK_LIMIT, "任务超出限制")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError("请使用 UTF-8 任务文本") from None
    clean(text, PROJECT_LIMIT)
    need(any(c.isprintable() and not c.isspace() for c in text), "任务不能为空")
    # This normalized hash is used for matching only. Never sign or authorize
    # the normalized text. Measurements, case and spacing stay in raw bytes.
    return text, task_hash(text)


def _model_aliases(raw, records):
    """Apply a reviewed display vocabulary only to its declared endpoint and version."""
    if raw is None:
        return {}
    data = read_json(raw, limit=PROJECT_LIMIT)
    clean(data, PROJECT_LIMIT)
    need(type(data) is list and len(data) <= 1000, "请提供型号别名数组")
    labels = {}
    for entry in data:
        need(
            type(entry) is dict
            and set(entry) == {"endpoint", "version", "name", "aliases"},
            "型号别名字段无效",
        )
        ident, name, names = entry["endpoint"], entry["name"], entry["aliases"]
        need(
            type(ident) is str and ident in records and ident not in labels,
            "型号别名端点未登记或重复",
        )
        item = records[ident]
        need(entry["version"] == item["version"], "型号别名与端点版本不符")
        need(type(names) is list and 0 < len(names) <= 32, "型号别名数量无效")
        need(
            all(
                type(s) is str
                and 0 < len(s) <= 120
                and s.strip()
                and s.isprintable()
                and "://" not in s
                and "@" not in s
                for s in [name, *names]
            ),
            "型号别名无效",
        )
        need(
            normalized(item["model"]) in {normalized(s) for s in [name, *names]},
            "型号别名未包含当前型号",
        )
        labels[ident] = " ".join(name.split())
    return labels


def _display_model(row):
    # Only fold a known family alias with a matching declared art provider.
    # Never rewrite an opaque adapter's requested model or its version.
    family = ALIAS.get(normalized(row["model"]))
    return family if family and family == row.get("provider") else row["model"]


def _column(plan):
    result = {}
    for step in plan["steps"]:
        for row in step["choices"]:
            selected = row["id"] in step["selected"]
            if row["source"] == "builtin" and not selected:
                continue
            result[step["id"], row["id"]] = {
                "selected": selected,
                "status": step["status"]
                if selected
                else ("available" if row["enabled"] else "blocked"),
                "reason": step["reason"] if selected else row["reason"],
            }
    return result


def review(source: Sources, *, against: bytes | None = None) -> Review:
    """Compare the authorized profile with a stricter offline task in memory.

    An optional destination catalogue is checked for additions/removals and
    rebinding. Its rows are never used to resolve this project's choices.
    """
    project = read_json(source.project, limit=PROJECT_LIMIT)
    clean(project, PROJECT_LIMIT)
    custom = _catalog(source.endpoints)
    records = {r["id"]: r for r in local_defaults()} | custom
    aliases = _model_aliases(source.aliases, custom)
    config = merge(policy_defaults(), migrate(project), records)
    export = encoded({"schema": SCHEMA, "project": config})
    need(len(export) <= PROJECT_LIMIT, "迁移后项目超出限制")
    instruction, match = _task(source.task)

    def preview(task=None):
        return _column(
            resolve(
                "review",
                0,
                config,
                records,
                0,
                False,
                instruction=instruction,
                task=task,
            )
        )

    original = preview()
    offline = preview({"profile": "desktop", "constraints": ["no_network"]})
    rows = []
    for (stage, ident), status in original.items():
        item = records[ident]
        local = offline[stage, ident]
        rows.append(
            {
                "stage": stage,
                "endpoint": ident,
                "label": item["label"],
                "zone": item["zone"],
                "protocol": item["protocol"],
                "provider": item.get("provider"),
                "model": item["model"],
                "display_model": aliases.get(ident, _display_model(item)),
                "version": item["version"],
                "timeout_s": item["timeout_s"],
                "max_inflight": item["max_inflight"],
                "configured": status,
                "offline": local,
                "differs": local != status,
            }
        )
    comparison = None
    if against is not None:
        destination = _catalog(against)
        changed = {}
        for ident in sorted(custom.keys() & destination.keys()):
            before, after = custom[ident], destination[ident]
            fields = sorted(
                k for k in before.keys() | after.keys() if before.get(k) != after.get(k)
            )
            if fields:
                changed[ident] = fields
        comparison = {
            "missing": sorted(custom.keys() - destination.keys()),
            "extra": sorted(destination.keys() - custom.keys()),
            "changed_fields": changed,
        }
        comparison["equal"] = not any(comparison.values())
    canonical = encoded(list(custom.values()))
    report = {
        "schema": "ft-migration-review/1",
        "read_only": True,
        "sent": False,
        "source": SCHEMA if project.get("schema") == SCHEMA else "review-only",
        "profile": config["profile"],
        "task_match": match,
        "source_sha256": {
            k: sha256(data).hexdigest()
            for k, data in vars(source).items()
            if data is not None
        },
        "canonical_sha256": {
            "project": sha256(export).hexdigest(),
            "bindings": digest(custom),
        },
        "catalog_comparison": comparison,
        "rows": rows,
    }
    return Review(source, export, canonical, report)


def main(argv=None):
    cli = argparse.ArgumentParser(description="离线对比项目与端点，只读，不探测服务")
    cli.add_argument("project", type=Path, help="项目导出或旧版禁用预演 JSON")
    cli.add_argument("--endpoints", type=Path, help="来源端点 JSON 数组")
    cli.add_argument("--against", type=Path, help="目标端点 JSON 数组，差异返回 3")
    cli.add_argument(
        "--aliases", type=Path, help="按执行端和版本核对的型号别名 JSON 数组"
    )
    cli.add_argument("--task", type=Path, help="可选的 UTF-8 原始任务文件")

    def read(path, size=MAX_BODY):
        need(path.is_file() and not path.is_symlink(), "只接受普通文件")
        with path.open("rb") as stream:
            return stream.read(size + 1)

    args = cli.parse_args(argv)
    try:
        source = Sources(
            read(args.project, PROJECT_LIMIT),
            read(args.endpoints) if args.endpoints else b"[]",
            read(args.task, TASK_LIMIT) if args.task else None,
            read(args.aliases, PROJECT_LIMIT) if args.aliases else None,
        )
        report = review(
            source, against=read(args.against) if args.against else None
        ).report
    except (OSError, ValueError, TypeError):
        cli.error("预检未通过，请检查文件、任务、项目限制与服务目录。未展示原始输入。")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    comparison = report["catalog_comparison"]
    return 3 if comparison and not comparison["equal"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
