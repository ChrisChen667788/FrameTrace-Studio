"""Offline cutover. No destructive replacement of workspaces."""

import argparse
import json
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .layers8 import project_graph
from .production import fingerprint, need
from .projects import Project
from .storage_profile import default_home


def verify(root):
    root = Path(root).resolve(strict=True)
    need(not (root / "workspace.sqlite").is_symlink(), "数据库不能为符号链接")
    with closing(
        sqlite3.connect((root / "workspace.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as db:
        need(
            db.execute("pragma integrity_check").fetchone()[0] == "ok"
            and not db.execute("pragma foreign_key_check").fetchall(),
            "备份完整性检查失败",
        )
        revisions = {}
        for pid, v, body in db.execute(
            "select pid,v,body from revision order by pid,v"
        ):
            p = Project.model_validate_json(body)
            revisions[pid, v] = [
                fingerprint(json.loads(body)),
                fingerprint(project_graph(pid, p)),
            ]
        need(revisions, "空工作区不能启用")
        manifest = root / "migration8.json"
        need(not manifest.is_symlink(), "迁移清单不能为链接")
        if manifest.exists():
            data = json.loads(manifest.read_text())
            need(
                type(data) is dict
                and type(data.get("revisions")) is list
                and data["revisions"],
                "迁移清单为空",
            )
            verified = set()
            for r in data["revisions"]:
                need(
                    type(r) is dict
                    and type(r.get("pid")) is str
                    and type(r.get("v")) is int
                    and {"body", "graph"} <= r.keys()
                    and (r["pid"], r["v"]) not in verified,
                    "重复或无效的迁移修订",
                )
                verified.add((r["pid"], r["v"]))
                need(
                    revisions.get((r["pid"], r["v"])) == [r["body"], r["graph"]],
                    "迁移清单与修订不符",
                )
            need(
                type(data.get("projects")) is int
                and len({pid for pid, _ in verified}) == data["projects"],
                "迁移项目数量与清单不符",
            )
        return {
            "root": str(root),
            "revisions": len(revisions),
            "digest": fingerprint([[*k, *v] for k, v in revisions.items()]),
        }


def selected_root(fallback):
    link = os.environ.get("FT_POINTER")
    return (
        verify(json.loads(Path(link).read_text())["active"]["root"])["root"]
        if link
        else default_home(fallback)
    )


def switch(path, expected, target=None):
    import fcntl

    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(str(path) + ".lock", "a") as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX)
        state = (
            json.loads(path.read_text())
            if path.exists()
            else {"seq": 0, "active": None, "history": []}
        )
        need(
            type(expected) is int and expected == state["seq"], "指针已变化，请重新核对"
        )
        rollback = target is None
        if rollback:
            need(state["history"], "没有可回退的工作区")
            target = state["history"][-1]["root"]
        above = verify(target)
        if rollback:
            need(
                above == state["history"][-1],
                "已停用的工作区内容发生变化，禁止自动回退，请独立核实目标",
            )
        if state["active"]:
            need(above["root"] != state["active"]["root"], "该工作区已启用")
            state["history"].append(verify(state["active"]["root"]))
        state.update(seq=expected + 1, active=above)
        # Keep the old pointer intact until the new file has been synced.
        # On ENOSPC/EIO, remove just the unpublished pointer.
        temp = None
        try:
            with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                json.dump(state, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, path)
            temp = None
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)
        return state


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="停止服务后切换，省略目标则回退")
    ap.add_argument("pointer")
    ap.add_argument("sequence", type=int)
    ap.add_argument("target", nargs="?")
    args = ap.parse_args()
    print(json.dumps(switch(args.pointer, args.sequence, args.target), indent=2))
