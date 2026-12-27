"""Local compare-and-swap. A preview only authorizes its exact payload once."""

import time, hashlib, secrets, json
from .projects import Project, validate_change
from .desk import current
from .store import Stale
from .production import fingerprint, need


def install(db):
    db.execute(
        """create table if not exists proposal8(token text primary key,pid text,v integer,body text,signature text,until integer,status text,stamp text default current_timestamp)"""
    )


def diff(a, b, path=""):
    if type(a) is dict and type(b) is dict:
        return [
            r
            for k in sorted(a.keys() | b.keys())
            for r in diff(a.get(k), b.get(k), f"{path}/{k}")
        ]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [
            r
            for i, (x, y) in enumerate(zip(a, b))
            for r in diff(
                x, y, path + "/" + (x.get("id", str(i)) if type(x) == dict else str(i))
            )
        ]
    return [] if a == b else [dict(field=path, before=a, after=b)]


def issue(store, pid, v, p, mode="工作室"):
    need(mode in ("引导", "工作室"), "审阅模式不可保存")
    _, old = store.read(pid, v)
    validate_change(old, p)
    delta = diff(old.model_dump(), p.model_dump())
    need(delta, "未发现改动")
    token = secrets.token_hex(24)
    until = int(time.time()) + 300
    sig = fingerprint([pid, v, p.model_dump(), until, mode])
    with store.tx() as db:
        current(db, pid, v)
        install(db)
        db.execute(
            "update proposal8 set body='',status='superseded' where pid=? and v=? and status='open'",
            (pid, v),
        )
        db.execute(
            "update proposal8 set status='expired',body='' where until<=? and status='open'",
            (int(time.time()),),
        )
        db.execute(
            "insert into proposal8(token,pid,v,body,signature,until,status) values(?,?,?,?,?,?,'open')",
            (
                hashlib.sha256(token.encode()).hexdigest(),
                pid,
                v,
                json.dumps([p.model_dump(), mode]),
                sig,
                until,
            ),
        )
    return dict(token=token, signature=sig, until=until, changes=delta)


def finish(store, pid, v, token, decision, mode="工作室"):
    with store.tx() as db:
        install(db)
        k = hashlib.sha256(token.encode()).hexdigest()
        row = db.execute(
            "select * from proposal8 where token=? and pid=? and v=?", (k, pid, v)
        ).fetchone()
        if not row or row["status"] != "open" or row["until"] <= int(time.time()):
            raise Stale("确认已用、已撤销或已到期，请重新预览")
        need(decision in ("accept", "cancel"), "未知操作")
        db.execute("update proposal8 set status=?,body='' where token=?", (decision, k))
        if decision == "cancel":
            return v
        current(db, pid, v)
        body, role = json.loads(row["body"])
        need(
            role == mode
            and mode in ("引导", "工作室")
            and fingerprint([pid, v, body, row["until"], mode]) == row["signature"],
            "角色或内容变化，请重新预览",
        )
        prior = Project.model_validate_json(
            db.execute(
                "select body from revision where pid=? and v=?", (pid, v)
            ).fetchone()[0]
        )
        return store.save_tx(
            db,
            pid,
            v,
            validate_change(prior, Project.model_validate(body)),
            "已确认 · " + row["signature"][:10],
        )


def mount(app, get_store):
    @app.post("/api/changes/{pid}/{v}/preview")
    def preview(pid: str, v: int, p: Project, mode: str = "工作室"):
        return issue(get_store(), pid, v, p, mode)

    @app.post("/api/changes/{pid}/{v}/finish")
    def decide(pid: str, v: int, decision: dict):
        store = get_store()
        ver = finish(
            store,
            pid,
            v,
            str(decision.get("token", "")),
            decision.get("action"),
            decision.get("mode"),
        )
        return (
            store.view(pid)
            if decision.get("action") == "accept"
            else dict(revision=ver)
        )

    @app.post("/api/changes/{pid}/{v}/suggest")
    def suggest(pid: str, v: int, body: dict):
        from .studio_ops.n002 import split, classify
        from .production import expect
        from importlib import import_module

        store = get_store()
        live, p = store.read(pid)
        if live != v:
            raise Stale("项目发生变化，请保留草稿后重新加载")
        q = expect(body.get("text"), 250)
        _, status = classify(q, p.kind)
        if status in ("已取消", "本机未提供这项操作"):
            return dict(summary=status, choices=[])
        chunks = [q] if status == "待确认" else split(q)
        need(0 < len(chunks) <= 12, "请将请求限制在十二项内")
        choices = {}
        other = False
        missing = []
        traces = []
        for chunk in chunks:
            candidates, reason = classify(chunk, p.kind)
            traces.append([fingerprint(chunk), reason, candidates])
            for key in candidates:
                spec = import_module(".studio_ops." + key, __package__).SPEC
                if spec["kind"] in ("all", p.kind):
                    choices[key] = spec["title"]
                else:
                    other = True
                    missing.append(
                        ("工业资产" if spec["kind"] == "cad" else "影片")
                        + " · "
                        + spec["title"]
                    )
        with store.tx() as db:
            db.execute(
                "create table if not exists routes86(kind text,version integer,parts text,stamp text default current_timestamp)"
            )
            db.execute(
                "insert into routes86(kind,version,parts) values(?,?,?)",
                (p.kind, v, json.dumps(traces, ensure_ascii=False)),
            )
        label = (
            ("多项请求，逐个选择" if len(chunks) > 1 else "选择工具")
            if choices
            else "未识别可用工具"
        )
        if other:
            label += " · 部分操作需要切换工程，请先保存草稿 · " + "、".join(missing[:2])
        return dict(
            summary=label + " · 仅打开工具，不写入工程" if choices else label,
            choices=[dict(id=k, title=t) for k, t in choices.items()][:10],
        )
