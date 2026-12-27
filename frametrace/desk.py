"""Local production desk. Metadata is separate from immutable project content."""

from typing import Literal, Annotated
from uuid import uuid4
from datetime import time
import json, re, shutil
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field
from .store import Stale
from .package import digest
from .projects import Project, validate_change, extract, check


def initialize(store):
    with store.tx() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS desk_notes(
        id INTEGER PRIMARY KEY, pid TEXT NOT NULL, v INTEGER NOT NULL,
        type TEXT NOT NULL, data TEXT NOT NULL, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(pid,v) REFERENCES revision(pid,v));
        CREATE INDEX IF NOT EXISTS desk_history ON desk_notes(pid,type,id);
        CREATE TABLE IF NOT EXISTS desk_archive(pid TEXT PRIMARY KEY, archived INTEGER NOT NULL);
        """)


def current(db, pid, base):
    row = db.execute("select max(v) from revision where pid=?", (pid,)).fetchone()
    if not row[0]:
        raise KeyError()
    if base != row[0]:
        raise Stale("项目已更新，请重新加载并复核")


def record(db, pid, v, kind, data):
    return db.execute(
        "insert into desk_notes(pid,v,type,data) values(?,?,?,?)",
        (pid, v, kind, json.dumps(data, ensure_ascii=False)),
    ).lastrowid


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


Text = Annotated[str, Field(min_length=1, max_length=220)]


class Brief(Body):
    base: int
    audience: Text
    goal: Text
    scope: Literal["内部", "脱敏交付", "待授权"]


class Fork(Body):
    v: int
    title: str = Field(min_length=1, max_length=18)


class Archive(Body):
    v: int
    archived: bool


class Draft(Body):
    base: int
    name: Text
    data: Project


class Merge(Body):
    draft: int


class Evidence(Body):
    v: int
    object: Text
    source: Text
    category: Literal["现场", "厂商", "同类参考", "教学假设"]
    rights: Literal["仅内部", "待确认", "允许展示"]


class Row(Body):
    ticket: Text
    occurred: str
    known: str
    state: Text


class AsOf(Body):
    ticket: Text
    event_cut: str
    knowledge_cut: str
    events: list[Row] = Field(min_length=1, max_length=100)
    create: bool = False


class Build(Body):
    pid: str = Field(pattern="^[0-9a-f]{32}$")
    v: int


class Batch(Body):
    jobs: list[Build] = Field(min_length=1, max_length=12)


def clock(s):
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", s):
        raise ValueError("请输入同一天内的 HH:MM 时间")
    return time.fromisoformat(s)


def compare(a, b, path=""):
    if a == b:
        return []
    if isinstance(a, dict) and isinstance(b, dict):
        return [
            row
            for k in sorted(a.keys() | b.keys())
            for row in compare(a.get(k), b.get(k), f"{path}.{k}".lstrip("."))
        ]
    if isinstance(a, list) and isinstance(b, list) and path == "shots":
        return compare({s["id"]: s for s in a}, {s["id"]: s for s in b}, path)
    return [dict(path=path, before=a, after=b)]


def impact(before, after):
    rows = compare(before.model_dump(), after.model_dump())
    out = []
    for s in after.shots:
        changed = [x["path"] for x in rows]
        keys = {
            x.removeprefix("shots." + s.id + ".").split(".", 1)[0]
            for x in changed
            if x.startswith("shots." + s.id + ".")
        }
        audio = "voice" in changed or bool(
            keys & {"narration", "lexicon", "wpm", "lead", "tail", "window"}
        )
        picture = (
            audio
            or bool(keys - {"locked", "note", "origin"})
            or any(k in changed for k in ("theme", "title"))
        )
        out.append(dict(id=s.id, sound=audio, visual=picture, reuse=not picture))
    return dict(
        changes=rows,
        shots=out,
        geometry=any(x["path"].startswith("params.") for x in rows),
        flags=check(after),
    )


_MISSING = object()


def resolve(base, local, latest, conflicts, key=""):
    if local == latest or base == latest:
        return local
    if base == local:
        return latest
    if all(isinstance(x, dict) for x in [base, local, latest]):
        missing = _MISSING
        result = {}
        for k in sorted(base.keys() | local.keys() | latest.keys()):
            r = resolve(
                base.get(k, missing),
                local.get(k, missing),
                latest.get(k, missing),
                conflicts,
                (key + "." + k).strip("."),
            )
            if r is not missing:
                result[k] = r
        return result
    if key == "shots" and len(base) == len(local) == len(latest):
        return [
            resolve(b, l, t, conflicts, key + "." + b["id"])
            for b, l, t in zip(base, local, latest)
        ]
    conflicts.append(
        dict(
            path=key,
            **{
                k: None if v is _MISSING else v
                for k, v in dict(base=base, local=local, latest=latest).items()
            },
        )
    )
    return latest


def fork_project(store, pid, req):
    _, src = store.read(pid, req.v)
    target = uuid4().hex
    data = src.model_copy(update={"title": req.title})
    names = set([src.reference] + [s.asset for s in src.shots]) - {""}
    folder = store.root / target
    try:
        for name in names:
            path = store.root / pid / "assets" / name
            if (
                path.is_symlink()
                or not path.is_file()
                or digest(path) != name.split(".")[0]
            ):
                raise ValueError("素材缺失或内容已改变，请先重连")
            out = folder / "assets" / name
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, out)
            if digest(out) != name.split(".")[0]:
                raise ValueError("素材发生变化，派生已取消")
        with store.tx() as db:
            db.execute(
                "insert into revision(pid,v,body,reason) values(?,1,?,?)",
                (target, data.model_dump_json(), f"派生自 {pid[:8]} R{req.v}"),
            )
            record(db, target, 1, "parent", dict(pid=pid, version=req.v))
    except Exception:
        if folder.is_dir():
            shutil.rmtree(folder)
        raise
    return store.view(target)


def mount(app, get_store):
    api = APIRouter(prefix="/api/desk")

    @api.get("/search")
    def search(
        q: str = "", kind: Literal["all", "cad", "film"] = "all", archived: bool = False
    ):
        store = get_store()
        needle = q.strip().casefold()
        if len(q) > 100:
            raise ValueError("请缩短关键词")
        found = []
        for x in store.listing():
            if x.get("archived", False) != archived or (
                kind != "all" and x["kind"] != kind
            ):
                continue
            v, p = store.read(x["pid"])
            keys = [("项目", p.title)]
            for s in p.shots:
                keys.extend(
                    (s.id + " " + key, val)
                    for key, val in [
                        ("出处", s.source),
                        ("摘录", s.quote),
                        ("送读", s.narration),
                        ("画面", s.text),
                        ("标题", s.title),
                    ]
                )
            for key, val in keys:
                at = val.casefold().find(needle)
                if at < 0:
                    continue
                found.append(
                    {
                        **x,
                        "v": v,
                        "field": key,
                        "snippet": val[max(at - 16, 0) : at + len(needle) + 34],
                    }
                )
                if len(found) >= 150:
                    return found
                if not needle:
                    break
        return found

    @api.get("/jobs")
    def jobs():
        store = get_store()
        with store.tx() as db:
            return [
                dict(r)
                for r in db.execute("""select pid,v,status,error,json_extract(body,'$.title') title
                from revision left join build using(pid,v) where v=(select max(v) from revision x where x.pid=revision.pid)
                order by revision.rowid desc""")
            ]

    @api.post("/jobs")
    def queue(batch: Batch):
        store = get_store()
        result = []
        for j in batch.jobs:
            try:
                submitted = store.submit(j.pid, j.v)
                result.append(
                    {
                        **j.model_dump(),
                        "status": store.view(j.pid)["status"],
                        "submitted": submitted is not None,
                    }
                )
            except (Stale, KeyError):
                result.append({**j.model_dump(), "status": "stale", "submitted": False})
        return result

    @api.post("/events")
    def events(req: AsOf):
        a, b = clock(req.event_cut), clock(req.knowledge_cut)
        visible = []
        for row in req.events:
            if clock(row.known) < clock(row.occurred):
                raise ValueError("获知时点不能早于事件")
            if (
                row.ticket == req.ticket
                and clock(row.occurred) <= a
                and clock(row.known) <= b
            ):
                visible.append(row)
        visible.sort(key=lambda x: (x.occurred, x.known))
        if len({(x.occurred, x.known) for x in visible}) < len(visible):
            raise ValueError("同单同时点记录重复，请核实顺序")
        result = dict(
            events=visible, state=visible[-1].state if visible else "无可引用事件"
        )
        if req.create:
            if not visible:
                raise ValueError("没有可引用事件，不能生成分镜")
            project = extract(
                "业务时点演练",
                [
                    "\n".join(
                        f"{x.ticket} 于 {x.occurred} {x.state}，获知时间 {x.known}。"
                        for x in visible
                    )
                ],
            )
            result["pid"] = get_store().create(project)
        return result

    @api.get("/{pid}/records")
    def records(pid: str):
        store = get_store()
        head, _ = store.read(pid)
        with store.tx() as db:
            return [
                {**dict(r), "data": json.loads(r["data"]), "outdated": head != r["v"]}
                for r in db.execute(
                    "select * from desk_notes where pid=? order by id desc", (pid,)
                )
            ]

    @api.put("/{pid}/brief")
    def brief(pid: str, req: Brief):
        with get_store().tx() as db:
            current(db, pid, req.base)
            return {"id": record(db, pid, req.base, "brief", req.model_dump())}

    @api.put("/{pid}/archive")
    def archive(pid: str, req: Archive):
        with get_store().tx() as db:
            current(db, pid, req.v)
            db.execute(
                "insert or replace into desk_archive(pid,archived) values(?,?)",
                (pid, int(req.archived)),
            )
        return req

    @api.post("/{pid}/fork")
    def fork(pid: str, req: Fork):
        return fork_project(get_store(), pid, req)

    @api.get("/{pid}/diff")
    def diff(pid: str, left: int, right: int):
        store = get_store()
        return compare(
            store.read(pid, left)[1].model_dump(),
            store.read(pid, right)[1].model_dump(),
        )

    @api.post("/{pid}/{v}/impact")
    def preview(pid: str, v: int, p: Project):
        store = get_store()
        head, old = store.read(pid)
        if head != v:
            raise Stale("项目已变更，请暂存后重新打开")
        return impact(old, validate_change(old, p))

    @api.post("/{pid}/drafts")
    def keep(pid: str, req: Draft):
        store = get_store()
        _, old = store.read(pid, req.base)
        validate_change(old, req.data)
        with store.tx() as db:
            return {"id": record(db, pid, req.base, "draft", req.model_dump())}

    @api.get("/{pid}/drafts")
    def drafts(pid: str):
        return [r for r in records(pid) if r["type"] == "draft"]

    @api.post("/{pid}/merge")
    def merge(pid: str, req: Merge):
        store = get_store()
        with store.tx() as db:
            row = db.execute(
                "select data,v from desk_notes where pid=? and type='draft' and id=?",
                (pid, req.draft),
            ).fetchone()
        if not row:
            raise KeyError()
        v, current_p = store.read(pid)
        base = store.read(pid, row["v"])[1]
        draft = Draft.model_validate_json(row["data"])
        conflicts = []
        values = resolve(
            base.model_dump(),
            draft.data.model_dump(),
            current_p.model_dump(),
            conflicts,
        )
        if conflicts:
            return dict(head=v, conflicts=conflicts, candidate=None)
        out = validate_change(current_p, Project.model_validate(values))
        return dict(
            head=v,
            conflicts=[],
            candidate=out,
            changes=compare(current_p.model_dump(), out.model_dump()),
        )

    @api.post("/{pid}/evidence")
    def evidence(pid: str, req: Evidence):
        store = get_store()
        _, p = store.read(pid, req.v)
        if req.object not in (
            list(p.params.keys()) if p.params else [s.id for s in p.shots]
        ) + ["项目"]:
            raise ValueError("所指对象不在本版")
        with store.tx() as db:
            current(db, pid, req.v)
            return {"id": record(db, pid, req.v, "evidence", req.model_dump())}

    @api.get("/{pid}/evidence")
    def list_evidence(pid: str):
        return [r for r in records(pid) if r["type"] == "evidence"]

    @api.get("/{pid}/links")
    def links(pid: str):
        store = get_store()
        head, src = store.read(pid)
        if not src.params:
            raise ValueError("请选择工业资产")
        index = store.listing()
        found = []
        unique = sum(x["pid"].startswith(pid[:8]) for x in index) == 1
        versions = {h["v"] for h in store.view(pid)["history"]}
        for x in index:
            if x["kind"] != "film":
                continue
            v, p = store.read(x["pid"])
            for s in p.shots:
                m = re.fullmatch(r"STEP · ([a-f0-9]{8}) / R(\d+)", s.source)
                if not m or m[1] != pid[:8]:
                    continue
                old = int(m[2])
                link = (
                    "未确认"
                    if not unique or old not in versions
                    else "滞后"
                    if old != head
                    else "当前"
                )
                found.append({**x, "v": v, "used": old, "shot": s.id, "status": link})
        return found

    app.include_router(api)
