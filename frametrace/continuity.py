"""Offline cutover. No destructive replacement of workspaces."""

import argparse, json, os, sqlite3, tempfile
from contextlib import closing
from pathlib import Path
from .production import need, fingerprint
from .projects import Project
from .layers8 import project_graph


def verify(root):
    root = Path(root).resolve(strict=True)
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
        if manifest.exists():
            for r in json.loads(manifest.read_text())["revisions"]:
                need(
                    revisions.get((r["pid"], r["v"])) == [r["body"], r["graph"]],
                    "迁移清单与修订不符",
                )
        return dict(
            root=str(root),
            revisions=len(revisions),
            digest=fingerprint([[*k, *v] for k, v in revisions.items()]),
        )


def selected_root(fallback):
    link = os.environ.get("FT_POINTER")
    return (
        verify(json.loads(Path(link).read_text())["active"]["root"])["root"]
        if link
        else fallback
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
            else dict(seq=0, active=None, history=[])
        )
        need(expected == state["seq"], "指针已变化，请重新核对")
        if not target:
            need(state["history"], "没有可回退的工作区")
            target = state["history"][-1]["root"]
        above = verify(target)
        if state["active"]:
            need(above["root"] != state["active"]["root"], "该工作区已启用")
            state["history"].append(verify(state["active"]["root"]))
        state.update(seq=expected + 1, active=above)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as out:
            json.dump(state, out)
            out.flush()
            os.fsync(out.fileno())
        os.replace(out.name, path)
        return state


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="停止服务后切换，省略目标则回退")
    ap.add_argument("pointer")
    ap.add_argument("sequence", type=int)
    ap.add_argument("target", nargs="?")
    args = ap.parse_args()
    print(json.dumps(switch(args.pointer, args.sequence, args.target), indent=2))
