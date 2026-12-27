"""Loopback team endpoint and headless workers. Workers have no workspace access."""

import argparse, base64, json, subprocess, os, urllib.request, urllib.parse, sys, tempfile
from pathlib import Path
from ..store import Store
from ..production import need, compact, fingerprint
from ..projects import Project
from .collab import scope, sha


class Directory:
    tx = Store.tx
    save_tx = Store.save_tx

    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        f = self.root / "workspace.sqlite"
        need(f.is_file() and not f.is_symlink(), "工作区不存在")


class Client:
    def __init__(self, port, key, card):
        self.url = f"http://127.0.0.1:{int(port)}/api/team/" + "/".join(
            urllib.parse.quote(str(k), safe="") for k in scope(*key)
        )
        self.headers = {
            "Authorization": "Bearer " + base64.b64encode(card).decode(),
            "x-frametrace": "local",
        }

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *args):
                return None

        self.opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), NoRedirect
        )

    def call(self, path, body=None, **headers):
        if isinstance(body, dict):
            headers["Content-Type"] = "application/json"
            body = compact(body).encode()
        req = urllib.request.Request(
            self.url + path, data=body, headers={**self.headers, **headers}
        )
        with self.opener.open(req, timeout=90) as resp:
            data = resp.read()
            return (
                json.loads(data)
                if resp.headers.get_content_type() == "application/json"
                else data
            )

    def cmd(self, action, **kw):
        return self.call("/command", dict(action=action, **kw))


def render(root):
    p = Project.model_validate_json((root / "in.json").read_text())
    if p.kind == "cad":
        from ..cad import build

        build(p.params, root)
    else:
        from ..media import render

        project = p.model_dump()
        selector = root / "segment.txt"
        if selector.exists():
            from . import split

            sid = selector.read_text()
            need(sid in dict(split.plan(p)), "镜号或计划无效")
            project["shots"] = [s for s in project["shots"] if s["id"] == sid]
        render(project, root, root / "cache")


def worker(client, job=None):
    task = client.cmd("claim", job=job)
    if not task["job"]:
        return {"status": "empty"}
    lease = {k: task[k] for k in ("job", "lease", "version")}
    with tempfile.TemporaryDirectory() as t:
        out = Path(t)
        need(fingerprint(task["snapshot"]) == task["source"], "来源不一致")
        (out / "in.json").write_text(compact(task["snapshot"]))
        if task.get("segment"):
            (out / "segment.txt").write_text(task["segment"])
        with subprocess.Popen(
            [sys.executable, "-m", __spec__.name, "render", t],
            stdout=subprocess.DEVNULL,
        ) as proc:
            try:
                while True:
                    try:
                        status = proc.wait(timeout=2)
                        break
                    except subprocess.TimeoutExpired:
                        client.cmd("renew", **lease)
            finally:
                if proc.poll() is None:
                    proc.terminate()
        if status:
            client.cmd("fail", **lease)
            raise ValueError("工作节点失败")
        movie = task["snapshot"]["kind"] == "film"
        data = (out / ("movie.mp4" if movie else "model.step")).read_bytes()
        seconds = (
            "&seconds=" + str(json.loads((out / "quality.json").read_text())["seconds"])
            if movie
            else ""
        )
        result = client.call(
            f"/jobs/{urllib.parse.quote(task['job'], safe='')}/commit?version={lease['version']}"
            + seconds,
            data,
            **{"x-lease": lease["lease"], "Content-Type": "application/octet-stream"},
        )
        need(result["sha"] == sha(data), "回片摘要不符")
        return {**result, "worker": os.getpid(), "render": proc.pid}


def main():
    parser = argparse.ArgumentParser()
    s = parser.add_subparsers(dest="mode", required=True)
    for name in ("serve", "worker", "render"):
        p = s.add_parser(name)
        if name != "worker":
            p.add_argument("home", type=Path)
        if name != "render":
            p.add_argument("--port", type=int, default=8951)
        if name == "worker":
            p.add_argument("tenant")
            p.add_argument("pid")
            p.add_argument("rev", type=int)
            p.add_argument("card", type=Path)
            p.add_argument("--job")
    a = parser.parse_args()
    if a.mode == "serve":
        from ..platform_next import isolated
        import uvicorn

        uvicorn.run(
            isolated(Directory(a.home)),
            host="127.0.0.1",
            port=a.port,
            access_log=False,
            proxy_headers=False,
        )
    elif a.mode == "render":
        render(a.home)
    else:
        client = Client(a.port, (a.tenant, a.pid, a.rev), a.card.read_bytes())
        print(compact(worker(client, a.job)))


if __name__ == "__main__":
    main()
