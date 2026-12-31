"""Offline film structure transfer. No old project object is imported or cloned."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from ..advisor.cli import OrderError, _parse
from ..decision_local.files import emit, output
from ..pipeline_registry.guard import need
from ..projects import Project, Shot
from ..store import Store

SCHEMA = "ft-neutral/1"
FORM = "ft-new-materials/1"
SLOT = ("motion", "lead", "tail", "window", "wpm")
CONTENT = ("title", "source", "quote", "text", "narration")
LIMIT = 128 * 1024


def _destination(target, source):
    path = Path(target)
    parent = path.parent.resolve(strict=True)
    need(not parent.is_relative_to(source.resolve()), "请在源目录外另建目录")
    need(
        not any((p / "workspace.sqlite").exists() for p in (parent, *parent.parents)),
        "输出目录不能放在已有工作区内",
    )
    return output(parent / path.name)


def _read_revision(root, pid, v):
    db = root / "workspace.sqlite"
    need(
        not root.is_symlink() and not db.is_symlink() and db.is_file(),
        "请选择本机工作区原目录",
    )
    need(
        isinstance(pid, str)
        and re.fullmatch("[0-9a-f]{32}", pid)
        and type(v) is int
        and 1 <= v < 2**63,
        "请提供项目编号及正整数修订",
    )

    def stamp():
        for ext in ("-wal", "-shm", "-journal"):
            side = db.with_name(db.name + ext)
            need(
                not side.exists() and not side.is_symlink(),
                "请先关闭源工作台，等待事务完成",
            )
        st = db.stat()
        return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns

    # Opening Store on the source would rewrite pending build records.
    before = stamp()
    uri = db.resolve().as_uri() + "?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("PRAGMA trusted_schema=OFF")
        row = conn.execute(
            "select body from revision where pid=? and v=? and length(cast(body as blob)) <= ?",
            (pid, v, LIMIT),
        ).fetchone()
    need(before == stamp(), "工作区已变化，请关闭后重试")
    need(row and isinstance(row[0], str), "未找到修订或内容过大")
    try:
        project = Project.model_validate(_parse(row[0], LIMIT), strict=True)
    except (ValueError, OrderError, RecursionError, TypeError):
        raise ValueError("原工程格式无效，请在源工作台核对") from None
    need(project.kind == "film", "仅支持影片修订")
    return project


def _summary(pin, count):
    return {
        "template_sha256": pin,
        "shots": count,
        "independent_acceptance": False,
        "approval_transferred": False,
        "dispatched": False,
    }


def export(workspace, pid, revision, destination):
    root = Path(workspace)
    project = _read_revision(root, pid, revision)
    slots = [{k: getattr(shot, k) for k in SLOT} for shot in project.shots]
    form = {"schema": SCHEMA, "theme": project.theme, "slots": slots}
    with _destination(destination, root) as stage:
        emit(stage / "template.json", form)
        pin = hashlib.sha256((stage / "template.json").read_bytes()).hexdigest()
        need(inspect(stage, pin) == form, "导出复读不一致")
    return _summary(pin, len(slots)) | {"needs_input": True}


def _read(path):
    need(not path.is_symlink() and path.is_file(), "仅接受普通文件")
    with path.open("rb") as handle:
        raw = handle.read(LIMIT + 1)
    need(0 < len(raw) <= LIMIT, "文件为空或超过 128 KiB")
    return raw


def _parse_object(raw):
    try:
        return _parse(raw, LIMIT)
    except (ValueError, OrderError, RecursionError):
        raise ValueError("需要不含重复字段的 UTF-8 JSON 对象") from None


def inspect(source, expected):
    root = Path(source)
    path = root / "template.json"
    need(
        not root.is_symlink() and root.is_dir() and list(root.iterdir()) == [path],
        "模板目录仅可包含 template.json",
    )
    raw = _read(path)
    need(hashlib.sha256(raw).hexdigest() == expected, "模板与另存摘要不一致")
    obj = _parse_object(raw)
    need(
        set(obj) == {"schema", "theme", "slots"}
        and obj["schema"] == SCHEMA
        and obj["theme"] in ("paper", "graphite")
        and type(obj["slots"]) is list
        and 1 <= len(obj["slots"]) <= 24,
        "模板版本或结构无效",
    )
    for row in obj["slots"]:
        need(type(row) is dict and set(row) == set(SLOT), "镜头结构字段不匹配")
        # Reuse the same validation as the editor. No placeholder reaches a draft.
        try:
            Shot(
                id="S01",
                title="标题",
                text="一步，二步",
                source="出处",
                quote="原文",
                narration="旁白",
                **row,
            )
        except ValueError:
            raise ValueError("动效、时窗或语速无效") from None
    return obj


def prepare(source, expected, destination):
    obj = inspect(source, expected)
    rows = [dict.fromkeys(CONTENT, "") for _ in obj["slots"]]
    with _destination(destination, Path(source)) as stage:
        emit(
            stage / "materials.json",
            {
                "schema": FORM,
                "template_sha256": expected,
                "title": "",
                "shots": rows,
            },
        )
    return _summary(expected, len(rows)) | {"needs_input": True, "template": obj}


def _new_project(template, expected, materials):
    data = _parse_object(_read(Path(materials)))
    need(
        set(data) == {"schema", "template_sha256", "title", "shots"}
        and data["schema"] == FORM
        and data["template_sha256"] == expected
        and type(data["shots"]) is list
        and len(data["shots"]) == len(template["slots"]),
        "请使用与此模板匹配的新材料表",
    )
    shots = []
    for i, (slot, content) in enumerate(
        zip(template["slots"], data["shots"], strict=True), 1
    ):
        need(
            type(content) is dict
            and set(content) == set(CONTENT)
            and all(
                isinstance(v, str) and v.isprintable() and v.strip()
                for v in content.values()
            ),
            f"第 {i} 镜请仅填写标题、出处、原文、画面文字及旁白",
        )
        try:
            shots.append(Shot(id=f"S{i:02}", **slot, **content))
        except ValueError:
            raise ValueError(f"第 {i} 镜请检查字数及逐项动效分句") from None
    title = data["title"]
    need(
        isinstance(title, str)
        and title.isprintable()
        and 1 <= len(title.strip()) <= 18,
        "请填写 1–18 字的新片名",
    )
    return Project(
        kind="film", title=title, shots=shots, theme=template["theme"], voice=False
    )


def draft(source, expected, materials, destination):
    template = inspect(source, expected)
    need(1 <= len(materials) <= 24, "单批限 1–24 份新材料")
    projects = [_new_project(template, expected, path) for path in materials]
    receipts = []
    with _destination(destination, Path(source)) as stage:
        for i, project in enumerate(projects, 1):
            name = f"draft-{i:02}"
            root = stage / name
            with closing(Store(root, seed_samples=False, build_samples=False)) as store:
                pid = store.create(project)
            with closing(Store(root, seed_samples=False, build_samples=False)) as store:
                need(
                    store.read(pid) == (1, project)
                    and len(store.listing()) == 1
                    and store.view(pid)["status"] == "draft",
                    "新草稿复开不一致",
                )
            receipts.append(
                {"workspace": name, "pid": pid, "revision": 1, "state": "draft"}
            )
        need(inspect(source, expected) == template, "生成期间模板发生变化")
    return _summary(expected, len(template["slots"])) | {"drafts": receipts}


def run(argv):
    parser = argparse.ArgumentParser(
        description="镜证 · 跨客户影片结构复用，仅生成本机未签草稿"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd in ("export", "prepare", "draft"):
        p = commands.add_parser(cmd)
        p.add_argument("--output", required=True, type=Path)
        if cmd == "export":
            p.add_argument("--workspace", required=True, type=Path)
            p.add_argument("--project", required=True)
            p.add_argument("--revision", required=True, type=int)
        else:
            p.add_argument("--source", required=True, type=Path)
            p.add_argument("--expected", required=True)
            if cmd == "draft":
                p.add_argument("--materials", nargs="+", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.command == "export":
        return export(args.workspace, args.project, args.revision, args.output)
    if args.command == "prepare":
        return prepare(args.source, args.expected, args.output)
    return draft(args.source, args.expected, args.materials, args.output)


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1:]), ensure_ascii=False, indent=2))
    except (OSError, sqlite3.Error):
        sys.exit("本机工作区或文件不可用，请检查目录、可用空间与写入权限。")
    except ValueError as exc:
        sys.exit(str(exc))
