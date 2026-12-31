"""Page/movie receipts. Remote access is a separate, explicitly authorized foreground operation."""

import http.client
import json
from contextlib import closing
from time import perf_counter
from urllib.parse import urlsplit

from ..pipeline_registry.guard import need
from ..runtime_next.common import number
from .queue import EXT, identity
from .storage import atomic, sha


def endpoint(url):
    parts = urlsplit(url)
    need(
        parts.hostname
        and (
            parts.scheme == "https"
            or parts.scheme == "http"
            and parts.hostname in {"127.0.0.1", "::1"}
        ),
        "远程对象需使用 HTTPS",
    )
    need(
        not parts.username
        and not parts.password
        and not parts.fragment
        and parts.path.startswith("/")
        and not parts.path.startswith("//"),
        "无效的对象地址",
    )
    return parts


def request(url, size, data=None):
    parsed = endpoint(url)
    connection = (
        http.client.HTTPSConnection
        if parsed.scheme == "https"
        else http.client.HTTPConnection
    )
    with closing(connection(parsed.hostname, parsed.port, timeout=20)) as client:
        path = parsed.path + ("?" + parsed.query if parsed.query else "")
        if data is None:
            client.request("GET", path)
        else:
            client.request("PUT", path, body=data, headers={"If-None-Match": "*"})
        with client.getresponse() as response:
            if data is not None and response.status in (200, 201, 204, 412):
                return
            if data is None and response.status == 404:
                raise FileNotFoundError
            need(data is None and response.status == 200, "对象存储没有返回成功回执")
            body = response.read(size + 1)
            need(len(body) == size, "对象长度不符")
            return body


def manifest(job, items, mapping, action, network):
    if mapping is None:
        need(not network, "联网时必须提供映射")
        return {}
    need(network is True, "外发需另行显式授权")
    need(
        mapping.keys() == {"batch", "revision", "source", "prefs", "objects"}
        and all(mapping.get(k) == v for k, v in identity(job).items())
        and mapping["batch"] == job["id"],
        "地址清单与修订不符",
    )
    refs = mapping["objects"]
    need(
        isinstance(refs, dict) and set(refs) == {str(x["idx"]) for x in items},
        "对象映射不完整",
    )
    result = {}
    seen = set()
    for row in items:
        idx = row["idx"]
        ref = refs[str(idx)]
        need(ref["content"] == row["content"], "对象摘要不符")
        get = endpoint(ref["get"])
        base = get._replace(query="").geturl()
        need(base not in seen, "对象地址重复")
        seen.add(base)
        if action == "send":
            need(
                endpoint(ref["put"])._replace(query="").geturl() == base,
                "上传和回读地址不一致",
            )
        result[idx] = dict(ref, scope=sha(base.encode()))
    return result


def items(q, batch):
    return q.db.execute(
        """SELECT idx,step,state,content,size FROM parts WHERE batch=?
        AND step IN ('pages','encode') ORDER BY idx""",
        (batch,),
    ).fetchall()


def transfer(
    q, batch, *, approved=False, action="send", limit=0, mapping=None, network=False
):
    need(approved is True and action in ("send", "fetch"), "需授权此次物料操作")
    number(limit, 0, 1000)
    job = q._job(batch)
    need(job["state"] == "done", "批次尚未制作完成")
    binding = q._check(job, action)
    expected = items(q, batch)
    refs = manifest(job, expected, mapping, action, network)
    done, reused = [], []
    elapsed = perf_counter()

    def check():
        current = q._job(batch)
        if current["state"] != "done" or binding != q._check(current, action):
            raise PermissionError("当前批次或授权已变化")

    for row in expected:
        check()
        idx, digest, extension = row["idx"], row["content"], EXT[row["step"]]
        area = "output" if row["step"] == "encode" else "cache"
        ref = refs.get(idx)
        scope = ref["scope"] if ref else "disk"

        def get(ref=ref, row=row, digest=digest, extension=extension):
            if ref:
                content = request(ref["get"], row["size"])
            else:
                target = q.directory("objects") / (digest + extension)
                if not target.exists():
                    raise FileNotFoundError
                content = q.read("objects", digest, extension).read_bytes()
            need(sha(content) == digest, "存储对象摘要不符")
            return content

        try:
            data = get()
            present = True
        except FileNotFoundError:
            if action == "fetch":
                raise
            check()
            data = q.read(area, digest, extension).read_bytes()
            need(sha(data) == digest, "待传文件不符")
            check()
            if ref:
                request(ref["put"], len(data), data)
            else:
                q.write("objects", data, extension)
            check()
            get()
            present = False
        with atomic(q.db):
            check()
            if action == "fetch":
                q.write(area, data, extension)
                check()
            else:
                q.db.execute(
                    "INSERT OR REPLACE INTO receipts VALUES(?,?,?,?,?)",
                    (batch, idx, digest, json.loads(job["clocks"])["object"], scope),
                )
            q._event(
                batch,
                "verified" if present and action == "send" else action,
                row["step"],
                idx,
                remote=bool(ref),
            )
        (reused if present and action == "send" else done).append(idx)
        if limit and len(done) >= limit:
            break
    return {
        "transferred": done,
        "verified_existing": reused,
        "remaining": len(expected) - len(done) - len(reused),
        "elapsed": perf_counter() - elapsed,
        "remote": bool(refs),
    }


def pages(q, batch):
    job = q._job(batch)
    need(job["kind"] == "pages", "仅适用课件")
    q._check(job, "read")
    refs = json.loads(job["spec"])["references"]
    records = []
    for row in items(q, batch):
        idx = row["idx"]
        verified = False
        try:
            if row["state"] == "done":
                q.read("cache", row["content"], ".pdf")
                verified = True
        except (OSError, ValueError):
            pass
        receipts = q.db.execute(
            "SELECT count(*) FROM receipts WHERE batch=? AND idx=? AND content=? AND expires>?",
            (batch, idx, row["content"], q.clock()),
        ).fetchone()[0]
        records.append(
            {
                "page": idx,
                "readable": verified,
                "referenced": idx in refs,
                "receipts": receipts,
                "hash": row["content"],
            }
        )
    return {
        "mapping": records,
        "missing": [row["page"] for row in records if not row["readable"]],
        "pending": [row["page"] for row in records if not row["receipts"]],
    }
