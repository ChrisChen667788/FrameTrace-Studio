"""Reopen a pinned independent bundle in a disposable workbench, never in FT_HOME."""

import argparse
import hashlib
import http.client
import json
import os
import platform
import re
import socket
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote

from ..advisor.cli import OrderError
from ..decision_next import check
from ..projects import Project, sample
from ..version import VERSION
from . import migration
from .files import digest, emit


def _stage(root, expected, host, scratch):
    """Keep the application side unopened until all source files are checked."""
    audit = migration._verify(root, host)
    check(audit["manifest"] == expected, "来源清单与独立摘要不符")
    check(not audit["issues"], " / ".join(audit["issues"]))
    paths = {k: v for k, v in audit["files"].items() if k.startswith("projects/")}
    check(0 < len(paths) == audit["projects"] <= 100, "每次复开 1–100 个工程")
    from ..store import Store

    projects = {}
    check(not scratch.exists() and not scratch.is_symlink(), "请提供空白工作区")
    check(
        not scratch.resolve().is_relative_to(root.resolve()), "工作区须在原件目录之外"
    )
    with closing(Store(scratch, build_samples=False, seed_samples=False)) as store:
        for name, pin in sorted(paths.items()):
            body = migration._load(root, name, pin)
            project = Project.model_validate(body)
            projects[store.create(project)] = (name, project.model_dump(mode="json"))
        with store.tx() as db:
            revisions = {
                (pid, v) for pid, v in db.execute("select pid, v from revision")
            }
            check(
                len(projects) == len(paths)
                and revisions == {(pid, 1) for pid in projects},
                "临时库修订与导入清单不一致",
            )
    return audit, projects


@contextmanager
def _workbench(scratch):
    """A new application instance must be able to read a closed SQLite store."""
    import uvicorn

    check(os.environ.get("FT_DEMO_BUILDS") == "manual", "请关闭自动构建")
    # The CLI imports app.py before starting its server thread. Its module-level
    # default app would otherwise resolve and read an unrelated production DB.
    pointer = os.environ.pop("FT_POINTER", None)
    try:
        from ..app import create_app
    finally:
        if pointer is not None:
            os.environ["FT_POINTER"] = pointer
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        service = uvicorn.Server(
            uvicorn.Config(
                create_app(scratch),
                access_log=False,
                log_level="error",
                ws="none",
                proxy_headers=False,
            )
        )
        thread = threading.Thread(
            target=service.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 60
            while not service.started:
                check(
                    thread.is_alive() and time.monotonic() < deadline,
                    "工作台启动失败或超时",
                )
                time.sleep(0.03)
            with closing(
                http.client.HTTPConnection("127.0.0.1", port, timeout=45)
            ) as client:

                def get(url):
                    client.request("GET", url)
                    response = client.getresponse()
                    check(response.status == 200, "工作台回读失败")
                    return response.read()

                yield get
        finally:
            service.should_exit = True
            thread.join(timeout=30)
            check(not thread.is_alive(), "工作台关闭超时")


class _Entrypoints(HTMLParser):
    def __init__(self):
        super().__init__()
        self.paths = set()

    def handle_starttag(self, tag, attrs):
        key = {"script": "src", "link": "href"}.get(tag)
        path = dict(attrs).get(key)
        if path:
            self.paths.add(path.removeprefix("/").removeprefix("./"))


def _read_web(root, get):
    """Verify the generated Vite entry points, lazy chunks and bytes served by HTTP."""
    files = {}
    for path in sorted(root.rglob("*")):
        check(not path.is_symlink(), "工作台包含链接")
        if path.is_file():
            files[path.relative_to(root).as_posix()] = digest(path)
    check("index.html" in files, "工作台入口缺失")
    entries = _Entrypoints()
    entries.feed((root / "index.html").read_text(encoding="utf-8"))
    entries.close()
    required = entries.paths
    check(
        all(any(p.endswith(ext) for p in required) for ext in (".js", ".css")),
        "工作台入口缺少脚本或样式",
    )
    # Vite writes both the preload map (assets/...) and sibling imports (./...).
    for name in files:
        if name.startswith("assets/") and name.endswith(".js"):
            source = (root / name).read_text(encoding="utf-8")
            for part in re.findall(
                r"""["'](?:/?assets/|\./)([\w.-]+\.(?:js|css|svg|wasm))["']""", source
            ):
                required.add("assets/" + part)
    missing = sorted(required - files.keys())
    check(not missing, "工作台缺少资源 " + "、".join(missing))
    for name, expected in files.items():
        url = "/" if name == "index.html" else "/" + quote(name)
        check(
            hashlib.sha256(get(url)).hexdigest() == expected, "工作台资源不一致 " + name
        )
    return files


def reopen(root, expected, host, scratch, *, web=False):
    audit, projects = _stage(root, expected, host, scratch)
    with _workbench(scratch) as get:
        files = (
            _read_web(Path(__file__).resolve().parents[2] / "client/release", get)
            if web
            else {}
        )
        listing = json.loads(get("/api/projects"))
        check(
            type(listing) is list
            and len(listing) == len(projects)
            and all(
                type(row) is dict
                and type(row.get("pid")) is str
                and row["pid"] in projects
                and type(row.get("v")) is int
                and row["v"] == 1
                and row.get("archived") is False
                and row.get("kind") == projects[row["pid"]][1]["kind"]
                and row.get("title") == projects[row["pid"]][1]["title"]
                for row in listing
            )
            and {row["pid"] for row in listing} == projects.keys(),
            "工作台项目列表与导入清单不一致",
        )
        for pid, (name, body) in projects.items():
            received = json.loads(get("/api/p/" + pid))
            check(
                received["pid"] == pid
                and type(received["v"]) is int
                and received["v"] == 1
                and received["data"] == body,
                "复开内容不一致 " + name,
            )
    check(migration._verify(root, host) == audit, "复开过程中原件发生变化")
    pins = {name: audit["files"][name] for name, _ in projects.values()}
    return {
        "manifest": expected,
        "config": audit["config"],
        "projects": len(pins),
        "http_reads": len(pins),
        "web_sha256": files.get("index.html"),
        "web_files": files,
        "raw": pins,
        "project_differences": 0,
        "executed_plugins": False,
    }


def samples(base):
    """Generate identical source projects in two explicitly different configurations."""
    source = base / "incoming"
    (source / "projects").mkdir(parents=True)
    ids = []
    for n in range(30):
        kind = ("heat", "flange", "panel", "sleeve", "rail")[n % 5]
        project = sample(kind).model_copy(update={"title": f"复开演练 {n + 1:02d}"})
        key = f"demo-{n + 1:02d}"
        emit(source / "projects" / (key + ".json"), project.model_dump(mode="json"))
        ids.append(key)
    bundles = []
    for version in (1, 2):
        config = {
            "schema": version,
            "locale": "zh",
            "theme": "dark" if version == 1 else "light",
            "private_note": "not exported",
        }
        path = source / "config.json"
        path.write_text(json.dumps(config))
        out = base / f"bundle-{version}"
        meta = migration.export(source, out, {"projects": ids, "dependencies": []})
        check("private_note" not in meta["config"], "非白名单字段被导出")
        bundles.append((out, meta["manifest"]))
    return bundles


def exercise(base, *, web=True):
    """An install, upgrade and rollback with a distinct server and DB at each stage."""
    (v1, old), (v2, new) = samples(base)
    original = {
        f"projects/{path.name}": digest(path)
        for path in (base / "incoming/projects").glob("*.json")
    }
    target = base / "installed"
    stages = {}
    first = None
    source = v1
    for name, host, pin, prev in [
        ("install", 1, old, None),
        ("upgrade", 2, new, old),
        ("rollback", 1, old, new),
    ]:
        rollback = name == "rollback"
        args = {"expected": pin, "previous": prev, "rollback": rollback}
        t0 = time.monotonic()
        preview = migration.install(source, target, host, **args)
        check(not preview["issues"] and not preview["applied"], "预演未通过")
        if prev:
            check(preview["changed"] == ["config.json"], "项目不应随配置迁移改变")
        check(target.exists() == bool(prev), "预演改变安装状态")
        if prev:
            check(digest(target / "manifest.json") == prev, "预演改变清单")
        result = migration.install(source, target, host, apply=True, **args)
        switched = time.monotonic()
        read = reopen(target, pin, host, base / ("work-" + name), web=web)
        if first is None:
            first = read
        check(read["raw"] == original and read["projects"] == 30, "工程原件有差异")
        check(read["config"] == preview["after"], "配置不一致")
        if rollback:
            check(read == first, "回退复开与首次安装不一致")
        stages[name] = {
            **read,
            "changed": preview["changed"],
            "switch_ms": round((switched - t0) * 1000),
            "total_ms": round((time.monotonic() - t0) * 1000),
        }
        if name == "install":
            source = v2
        if name == "upgrade":
            source = Path(result["backup"])
    check(stages["rollback"]["switch_ms"] <= 300000, "配置回退超过五分钟")
    return stages


def main(argv=None):
    p = argparse.ArgumentParser(description="在一次性工作台复开，绝不修改原工作区")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--exercise", action="store_true")
    group.add_argument("--source", type=Path)
    p.add_argument("--expected")
    p.add_argument("--host", type=int)
    args = p.parse_args(argv)
    if args.source and (not args.host or not args.expected):
        p.error("实际材料需要 --expected 清单摘要和 --host 版本上限")
    if args.exercise and (args.host is not None or args.expected is not None):
        p.error("演练不接收外来清单和版本")
    os.environ["FT_DEMO_BUILDS"] = "manual"
    try:
        with tempfile.TemporaryDirectory(prefix="ft-reopen-") as tmp:
            base = Path(tmp)
            stages = (
                exercise(base)
                if args.exercise
                else {
                    "read": reopen(
                        args.source, args.expected, args.host, base / "work", web=True
                    )
                }
            )
        data = {
            "schema": "ft-reopen/1",
            "version": VERSION,
            "runtime": platform.system(),
            "machine": platform.machine(),
            "interfaces": sorted(name for _, name in socket.if_nameindex()),
            "uid": os.geteuid() if hasattr(os, "geteuid") else None,
            "synthetic": args.exercise,
            "stages": stages,
            "independent_acceptance": False,
        }
        print(json.dumps(data, ensure_ascii=False))
    except (
        ValueError,
        KeyError,
        TypeError,
        OrderError,
        OSError,
        RuntimeError,
        http.client.HTTPException,
    ) as e:
        print(
            str(e) if type(e) is ValueError else "无法验证复开，请核对环境、授权和材料",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
