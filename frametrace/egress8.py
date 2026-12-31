"""Trace local dependencies of a run. File names never grant rights."""

import hashlib
import json
import os
import re
from datetime import date
from functools import lru_cache

from .production import compact, digest, need
from .studio_ops.v102 import permission


def schema(db):
    db.execute(
        "create table if not exists derivation8(rid text primary key,parents text not null,sources text not null,until text)"
    )
    db.execute(
        "create table if not exists outbound8(id integer primary key,pid text,v integer,object text,audience text,status text,hashes text,stamp text default current_timestamp)"
    )


def keys(p):
    return {key[:64] for key in [p.reference, *[s.asset for s in p.shots]] if key}


def art_ancestry(db, pid, hashes):
    """Expand the project-local source graph once per asset, even with cycles."""
    refs = set(hashes)
    need(len(refs) <= 2000, "原件指纹过多，请分批处理")
    if (
        refs
        and db.execute(
            "select 1 from sqlite_master where type='table' and name='art_sources'"
        ).fetchone()
    ):
        pending = list(refs)
        while pending:
            for (src,) in db.execute(
                "select source from art_sources where pid=? and asset=?",
                (pid, pending.pop()),
            ):
                if src not in refs:
                    refs.add(src)
                    need(len(refs) <= 2000, "原件指纹过多，请分批处理")
                    pending.append(src)
    return refs


def sources(db, r, seen=None):
    schema(db)
    seen = seen if seen is not None else set()
    if r["rid"] in seen:
        return set(), []
    seen.add(r["rid"])
    index = db.execute(
        "select sources,until from derivation8 where rid=?", (r["rid"],)
    ).fetchone()
    if index:
        return set(json.loads(index["sources"])), [index["until"]] if index[
            "until"
        ] else []
    hashes = {f["sha256"] for f in r["files"]}
    hashes.update(
        x["sha256"]
        for x in r["inputs"].values()
        if type(x) == dict and "sha256" in x and type(x["sha256"]) == str
    )
    extra = r["result"].get("data", {}).get("source_hashes", [])
    if isinstance(extra, list):
        hashes.update(
            h for h in extra if isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h)
        )
    expiry = r["result"].get("data", {}).get("until")
    return hashes, [expiry] if isinstance(expiry, str) and re.fullmatch(
        r"\d{4}-\d{2}-\d{2}", expiry
    ) else []


def bind(db, c, row):
    hashes, limits = sources(db, row)
    hashes.update(keys(c.project))
    for parent in c.dependencies.values():
        h, u = sources(db, parent)
        hashes.update(h)
        limits.extend(u)
    db.execute(
        "insert into derivation8 values(?,?,?,?)",
        (
            row["rid"],
            compact(sorted(c.dependencies)),
            compact(sorted(hashes)),
            min(limits, default=""),
        ),
    )


def inspect(db, hashes, until, external=False):
    issues = []
    for h in sorted(hashes):
        s = permission(db, h)
        if s in ("已撤回", "已过期") or (external and s != "允许展示"):
            issues.append((h[:12], s))
    if until and min(until) < date.today().isoformat():
        issues.append(("期限", min(until)))
    return issues


def check_run(store, r):
    with store.tx() as db:
        failed = inspect(db, *sources(db, r))
    need(
        not failed,
        "素材受限 · " + str(failed[:3]) + "。请更新许可或更换原件后重新生成。",
    )


def _file_identity(path):
    info = path.stat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@lru_cache(maxsize=32)
def _preview_checksum(path, identity):
    value = digest(path)
    need(identity == _file_identity(path), "预览期间文件已更新，请重新打开")
    return value


def _media_digest(path, request):
    # Only memoize the byte identity of a built local movie. A grant, expiry,
    # withdrawal, or any other permission result must never enter this cache.
    # On Windows ctime is not a change timestamp, so read the file as before.
    if (
        os.name == "posix"
        and path.name == "movie.mp4"
        and request.method == "GET"
        and request.headers.get("range", "").startswith("bytes=")
        and not request.headers.get("x-ft-grant")
        and not request.query_params
        and not path.is_symlink()
    ):
        identity = _file_identity(path)
        if identity[1] and identity[2] >= 4 * 1024**2 and identity[4] % 1_000_000_000:
            checksum = _preview_checksum(path, identity)
            need(identity == _file_identity(path), "预览期间文件已更换，请重新定位")
            return checksum
    return digest(path)


def _matches_review(db, pid, rev, name, requested, observed, run):
    """Match the selected workbench receipt, not a sidecar near the video."""
    if not re.fullmatch(r"[a-f0-9]{64}", requested):
        return False
    if run is not None:
        # checked() already checked the program bytes on the studio route.
        entries = [f for f in run["files"] if f["name"] == name]
        return (
            run["op"] == "x401"
            and name == "program.mp4"
            and len(entries) == 1
            and entries[0]["sha256"] == requested
        )
    if not observed or requested != observed:
        return False
    result = db.execute(
        "select report from build where pid=? and v=? and status='ready' and error is null",
        (pid, rev),
    ).fetchone()
    if not result or not result[0]:
        return False
    try:
        report = json.loads(result[0])
    except (ValueError, TypeError):
        return False
    if not isinstance(report, dict):
        return False
    if name == "movie.mp4":
        return requested == report.get("sha256")
    shots = report.get("shots")
    if not re.fullmatch(r"S\d\d\.mp4", name) or not isinstance(shots, list):
        return False
    matches = [
        s.get("sha256")
        for s in shots
        if isinstance(s, dict) and s.get("id") == name[:-4]
    ]
    return matches == [requested]


def outgoing(store, request):
    """Check the routed resource before returning the response body to the caller."""
    params = request.path_params
    pid = params.get("pid")
    path = request.url.path
    if not pid or request.method not in ("GET", "HEAD"):
        return
    if path.startswith("/api/handoff/") and not (
        path.endswith(("/preview", "/course.zip", "/receipt.json"))
        or "/worksheet/" in path
    ):
        return
    if not (
        path.startswith(("/api/files/", "/api/industrial/", "/api/handoff/"))
        or "/ref/" in path
        or (params.get("rid") and params.get("name"))
    ):
        return
    ver = params.get("v")
    if not ver and not params.get("key"):
        return
    rev, p = store.read(pid, int(ver) if ver else None)
    hashes = keys(p)
    if params.get("key"):
        hashes = {params["key"][:64]}
    name = params.get("name", "")
    rid = params.get("rid")
    review = request.headers.get("x-ft-review")
    observed = None
    run = None
    limits = []
    if not rid and name and path.startswith("/api/files/"):
        root = store.root / pid / str(rev)
        file = root / ("shots" if re.fullmatch(r"S\d\d\.mp4", name) else "") / name
        if file.is_file():
            actual = _media_digest(file, request)
            if (
                review is not None
                and not file.is_symlink()
                and file.resolve().is_relative_to(root.resolve())
            ):
                observed = actual
            hashes.add(actual)
    audience = request.query_params.get("audience", "internal")
    need(audience in ("external", "internal"), "受众无效")
    with store.tx() as db:
        schema(db)
        if rid:
            from .workbench import unpack

            item = db.execute(
                "select * from studio_run where pid=? and v=? and rid=?",
                (pid, rev, rid),
            ).fetchone()
            need(item, "来源丢失")
            run = unpack(item)
            inputs, limits = sources(db, run)
            hashes.update(inputs)
        if (
            hashes
            and db.execute(
                "select 1 from sqlite_master where type='table' and name='art_sources'"
            ).fetchone()
        ):
            # Follow all earlier selected-image derivations, including repeated edits.
            edges = {}
            for asset, source in db.execute(
                "select asset,source from art_sources where pid=?", (pid,)
            ):
                edges.setdefault(asset, set()).add(source)
            pending = list(hashes)
            while pending:
                new = edges.get(pending.pop(), set()) - hashes
                hashes.update(new)
                pending.extend(new)
        issues = inspect(db, hashes, limits, audience == "external")
        if review is not None and not _matches_review(
            db, pid, rev, name, review, observed, run
        ):
            issues.append(("审片文件与生成回执不符", "恢复原件并重新核验"))
        if rid and stale_chain(db, rid):
            issues.append(("来源或裁决已更换", "按新版重新核稿"))
        if (
            request.headers.get("x-ft-grant")
            or request.query_params.get("permit") == "once"
        ) and (not consume(db, request) or audience != "external"):
            issues.append(("一次性凭据失效", "重新发起展示下载"))
        if (
            rid
            and audience == "external"
            and item["op"] == "v301"
            and json.loads(item["result"]).get("data", {}).get("internal_only")
        ):
            issues.append(("原生交接包", "仅限内部使用"))
        if (
            rid
            and audience == "external"
            and item["op"] in {"slurry", "circuit", "x602"}
            and json.loads(item["result"]).get("data", {}).get("internal_only")
        ):
            issues.insert(0, ("物料衡算与工艺核稿", "仅限内部复核"))
        if rid and audience == "external" and name in ("private-map.json", "host.json"):
            issues.append(("主持人映射", "只发评审包"))
        if (
            rid
            and audience == "external"
            and item["op"] in ("n024", "x101")
            and json.loads(item["inputs"]).get("audience") != "公开"
        ):
            issues.append(("内部核稿", "重新制作公开版"))
        db.execute(
            "insert into outbound8(pid,v,object,audience,status,hashes) values(?,?,?,?,?,?)",
            (
                pid,
                rev,
                path[:500],
                audience,
                "拒绝" if issues else "已放行",
                compact(sorted(hashes)),
            ),
        )
    need(
        not issues,
        "此文件不可出站 · "
        + str(issues[:4])
        + " · 请更新授权或更换原件，内审件禁止转发。",
    )


def stale_chain(db, rid):
    # A comparison run may legitimately depend on an older binding. Follow
    # normalization inputs of the active review, not its comparison history.
    previous = {
        "n024": {"n021", "n022", "n023"},
        "n023": {"n021", "n022"},
        "n022": {"n021"},
        "x101": {"n021", "n022", "n023"},
    }
    todo = [rid]
    visited = set()
    while todo:
        key = todo.pop()
        if key in visited:
            continue
        visited.add(key)
        row = db.execute(
            "select pid,v,op,parents from studio_run join derivation8 using(rid) where rid=?",
            (key,),
        ).fetchone()
        if not row:
            continue
        pid, v, op, parents = row
        if op not in previous:
            continue
        for k in json.loads(parents):
            part = db.execute(
                "select op from studio_run where rid=? and pid=? and v=?", (k, pid, v)
            ).fetchone()
            if not part:
                return True
            if part[0] not in previous[op]:
                continue
            last = db.execute(
                "select rid from studio_run where pid=? and v=? and op=? order by seq desc limit 1",
                (pid, v, part[0]),
            ).fetchone()
            if not last or last[0] != k:
                return True
            todo.append(k)
    return False


def ticket_table(db):
    db.execute(
        "create table if not exists gate86(id text primary key,path text,expires integer,epoch integer)"
    )


def consume(db, request):
    import time

    ticket_table(db)
    code = request.headers.get("x-ft-grant", "")
    if not code:
        return False
    return (
        db.execute(
            "delete from gate86 where id=? and path=? and expires>? and epoch=(select coalesce(max(id),0) from rights_log)",
            (
                hashlib.sha256(code.encode()).hexdigest(),
                request.url.path,
                int(time.time()),
            ),
        ).rowcount
        == 1
    )


def mount(app, get_store):
    @app.post("/api/transfers/issue")
    def transfer(data: dict):
        import secrets
        import time
        from urllib.parse import unquote

        from .studio_ops.v102 import prepare

        path = unquote(data.get("path", ""))
        need(
            path.startswith("/api/")
            and len(path) < 550
            and ".." not in path
            and "?" not in path,
            "出口路径无效",
        )
        code = secrets.token_urlsafe(32)
        with get_store().tx() as db:
            prepare(db)
            ticket_table(db)
            db.execute("delete from gate86 where expires<=?", (int(time.time()),))
            db.execute(
                "insert into gate86 select ?,?,?,coalesce(max(id),0) from rights_log",
                (
                    hashlib.sha256(code.encode()).hexdigest(),
                    path,
                    int(time.time()) + 30,
                ),
            )
        return {"grant": code}
