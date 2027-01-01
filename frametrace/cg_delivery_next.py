"""Project inventory, change propagation and rights for private CG handovers.

Frame numbers are one-based, inclusive pairs. Dates are inclusive civil dates.
No inferred licences, rendering, external I/O or human approval.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import unicodedata
from collections import defaultdict
from datetime import date
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from .cg_field import require
from .cg_render import digest

STATIC = {"mesh", "texture", "drawing", "material", "evidence", "reference"}
TIMED = {
    "cache",
    "shot",
    "proxy",
    "master",
    "narration",
    "music",
    "effects",
    "subtitle",
    "grade",
    "overlay",
}
ROLES = STATIC | TIMED
NAME = r"[a-zA-Z][a-zA-Z0-9_-]{0,63}"
HASH = r"[a-f0-9]{64}"
SUFFIXES = {
    "blend",
    "glb",
    "gltf",
    "stl",
    "stp",
    "step",
    "obj",
    "ply",
    "exr",
    "png",
    "jpg",
    "jpeg",
    "webp",
    "tif",
    "tiff",
    "hdr",
    "npz",
    "json",
    "csv",
    "edl",
    "svg",
    "pdf",
    "mp4",
    "mov",
    "mkv",
    "webm",
    "wav",
    "flac",
    "srt",
    "vtt",
    "txt",
    "md",
    "abc",
    "usdc",
    "usd",
}
FIELDS = {"path", "role", "inputs", "span", "access", "until", "permit"}
LIMIT = 20000


def iso_day(value):
    require(
        type(value) is str and date.fromisoformat(value).isoformat() == value,
        "需要 YYYY-MM-DD 日期",
    )
    return value


def logical(path):
    require(
        type(path) is str and 0 < len(path) <= 400 and len(path.split("/")) <= 12,
        "素材路径无效",
    )
    for s in path.split("/"):
        require(
            s
            and s.strip(" .") == s
            and len(s.encode()) <= 240
            and not re.search(r'[\\:<>"?*|]', s)
            and not re.fullmatch(
                r"(con|prn|aux|nul|com[1-9]|lpt[1-9])", s.split(".")[0], re.IGNORECASE
            )
            and all(not unicodedata.category(c).startswith("C") for c in s),
            "非法路径或设备名",
        )
    return unicodedata.normalize("NFC", path).casefold()


def clean_name(key):
    require(
        type(key) is str and re.fullmatch(NAME, key), "标识只允许字母开头的简短代号"
    )


def material(path):
    key = logical(path)
    require(
        key.rsplit(".", 1)[-1] in SUFFIXES
        and not re.search(
            r"(?:^|[/_. -])(?:credentials?|token|api[_-]?key|password|secrets?|private[_-]?key|config|auth|settings|env)(?:$|[/_. -])",
            key,
        ),
        "配置、凭证及非素材类型不能收件",
    )
    return key


def real_root(folder):
    require(
        folder.is_absolute()
        and folder.resolve(strict=True) == folder
        and folder.is_dir(),
        "需要无重定向的绝对目录",
    )
    return folder


def stable(root, relative, out=None):
    """Read one explicit file, verify its identity before, during and after a copy."""
    logical(relative)
    source = real_root(root) / relative

    def version(st):
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    def inspect():
        st = source.lstat()
        require(
            source.resolve(strict=True) == source
            and stat.S_ISREG(st.st_mode)
            and st.st_size > 0,
            "素材为空、被重定向或不是普通文件",
        )
        return version(st)

    before = inspect()
    h = hashlib.sha256()
    with source.open("rb") as stream:
        require(version(os.fstat(stream.fileno())) == before, "读取前源文件改变")
        for block in iter(lambda: stream.read(2**20), b""):
            h.update(block)
            if out is not None:
                out.write(block)
        require(
            version(os.fstat(stream.fileno())) == before == inspect(),
            "读取中源文件改变",
        )
    return {"sha": h.hexdigest(), "bytes": before[2]}


def clock(doc):
    fps = doc["fps"]
    require(
        type(fps) is list
        and len(fps) == 2
        and all(type(x) is int and 1 <= x <= 1000000 for x in fps)
        and math.gcd(*fps) == 1
        and fps[1] <= fps[0] <= 240 * fps[1]
        and type(doc["length"]) is int
        and 1 <= doc["length"] <= 100_000_000,
        "时基无效或未约分",
    )
    return fps


def pair(span, length):
    require(
        type(span) is list
        and len(span) == 2
        and all(type(x) is int for x in span)
        and 1 <= span[0] <= span[1] <= length,
        "帧范围无效",
    )
    return span


def layers(rows):
    graph = TopologicalSorter({key: rows[key]["inputs"] for key in sorted(rows)})
    try:
        graph.prepare()
    except CycleError as error:
        raise ValueError("依赖循环 " + " → ".join(error.args[1])) from error
    result = []
    while graph.is_active():
        group = sorted(graph.get_ready())
        result.append(group)
        graph.done(*group)
    return result


def validate(doc, frozen=True):
    required = {"project", "fps", "length", "items"}
    require(
        type(doc) is dict
        and set(doc) == (required | ({"schema", "id"} if frozen else set())),
        "清单字段不符",
    )
    clean_name(doc["project"])
    clock(doc)
    rows = doc["items"]
    require(type(rows) is dict and 0 < len(rows) <= LIMIT, "清单为空或过大")
    seen = set()
    sizes = {}
    for key, row in rows.items():
        clean_name(key)
        require(
            type(row) is dict
            and set(row) == FIELDS | ({"sha", "bytes"} if frozen else set()),
            "素材字段不符",
        )
        name = material(row["path"])
        require(name not in seen, "同卷、大小写或规范化路径冲突")
        seen.add(name)
        require(
            row["role"] in ROLES and row["access"] in ("local", "review"),
            "未登记角色或许可",
        )
        if row["role"] in STATIC:
            require(row["span"] is None, "静态素材不可带时间窗")
        else:
            pair(row["span"], doc["length"])
        if row["until"] is not None:
            iso_day(row["until"])
        if row["permit"] is not None:
            require(
                type(row["permit"]) is str and re.fullmatch(HASH, row["permit"]),
                "许可摘要不符",
            )
        links = row["inputs"]
        require(
            type(links) is list
            and len(links) <= 512
            and all(type(x) is str and x in rows for x in links)
            and len(links) == len(set(links)),
            "输入重复或上游缺失",
        )
        if frozen:
            require(
                type(row["sha"]) is str
                and re.fullmatch(HASH, row["sha"])
                and type(row["bytes"]) is int
                and row["bytes"] > 0
                and sizes.setdefault(row["sha"], row["bytes"]) == row["bytes"],
                "对象大小或摘要无效",
            )
    for name in seen:
        require(not any(str(p) in seen for p in Path(name).parents), "父目录被文件占用")
    layers(rows)
    if frozen:
        require(
            doc["schema"] == "ft.package.1"
            and digest({k: v for k, v in doc.items() if k != "id"}) == doc["id"],
            "快照摘要不一致",
        )
    return doc


def seal(data):
    base = {**data, "schema": "ft.package.1"}
    return validate(base | {"id": digest(base)})


def freeze(root, plan):
    validate(plan, False)
    entries = {
        key: row | stable(root, row["path"]) for key, row in plan["items"].items()
    }
    return seal(json.loads(json.dumps(plan | {"items": entries})))


def walk(rows, keys, down=False, *, aliases=False):
    todo = list(keys)
    require(todo and all(k in rows for k in todo), "未找到指定素材")
    edges = defaultdict(list)
    for key, row in rows.items():
        for dep in row["inputs"]:
            if down:
                edges[dep].append(key)
            else:
                edges[key].append(dep)
    if aliases:
        first = {}
        for key, row in rows.items():
            peer = first.setdefault(row["sha"], key)
            if peer != key:
                edges[key].append(peer)
                edges[peer].append(key)
    reached = set(todo)
    while todo:
        for other in edges[todo.pop()]:
            if other not in reached:
                reached.add(other)
                todo.append(other)
    return sorted(reached)


def objects(doc):
    return {r["sha"]: r["bytes"] for r in doc["items"].values()}


def totals(doc):
    roles = defaultdict(lambda: {"items": 0, "bytes": 0, "frames": 0})
    logical_bytes = 0
    for r in doc["items"].values():
        role = roles[r["role"]]
        role["items"] += 1
        logical_bytes += r["bytes"]
        role["bytes"] += r["bytes"]
        if r["span"]:
            role["frames"] += r["span"][1] - r["span"][0] + 1
    actual = sum(objects(doc).values())
    return {
        "roles": dict(roles),
        "bytes": logical_bytes,
        "unique": actual,
        "saved": logical_bytes - actual,
    }


def samples(doc, span, rate=48000):
    a, b = pair(span, doc["length"])
    n, d = clock(doc)
    require(type(rate) is int and 8000 <= rate <= 384000, "采样率无效")
    return [(2 * i * d * rate + n) // (2 * n) for i in (a - 1, b)]


def shot_window(doc, span, handle=0):
    a, b = pair(span, doc["length"])
    require(type(handle) is int and 0 <= handle <= doc["length"], "余量无效")
    return [max(1, a - handle), min(b + handle, doc["length"])]


def select(doc, span, roles, handle=0):
    require(roles and set(roles) <= TIMED, "需要选时间线角色")
    a, b = shot_window(doc, span, handle)
    rows = doc["items"]
    return walk(
        rows,
        [
            k
            for k, r in rows.items()
            if r["role"] in roles and r["span"][0] <= b and r["span"][1] >= a
        ],
    )


def ranges(spans, length):
    events = defaultdict(int)
    for a, b in spans:
        pair([a, b], length)
        events[a] += 1
        events[b + 1] -= 1
    events[length + 1] += 0
    pos = 1
    count = 0
    out = {"gaps": [], "overlap": [], "used": []}
    for boundary, change in sorted(events.items()):
        if pos < boundary:
            names = (
                ("gaps",)
                if not count
                else ("used", "overlap")
                if count > 1
                else ("used",)
            )
            for name in names:
                target = out[name]
                if target and target[-1][1] == pos - 1:
                    target[-1][1] = boundary - 1
                else:
                    target.append([pos, boundary - 1])
        pos = boundary
        count += change
    return out


def coverage(doc, role):
    require(role in TIMED, "未知时间线角色")
    return ranges(
        [r["span"] for r in doc["items"].values() if r["role"] == role], doc["length"]
    )


def rights(doc, day, revoked=(), before=None):
    iso_day(day)
    denied = set(revoked)
    require(all(re.fullmatch(HASH, s) for s in denied), "撤销摘要无效")
    rows = doc["items"]
    # Never upgrade the same permit for identical bytes on a rename or term edit.
    prior = {}
    if before is not None:
        for old in before["items"].values():
            k = (old["sha"], old["permit"])
            local, until = prior.get(k, (False, "9999-12-31"))
            prior[k] = (
                local or old["access"] == "local",
                min(until, old["until"] or "9999-12-31"),
            )
    by_hash = defaultdict(set)
    for r in rows.values():
        issues = by_hash[r["sha"]]
        local, until = prior.get((r["sha"], r["permit"]), (False, "9999-12-31"))
        if r["access"] == "review" and (local or (r["until"] or "9999-12-31") > until):
            issues.add("permit_scope")
        if r["access"] == "local":
            issues.add("local")
        if r["until"] and r["until"] < day:
            issues.add("expired")
        if not r["permit"]:
            issues.add("missing_permit")
        if r["permit"] in denied or r["sha"] in denied:
            issues.add("revoked")
    blockers = {
        k: sorted(by_hash[r["sha"]]) for k, r in rows.items() if by_hash[r["sha"]]
    }
    return {
        "issues": blockers,
        "affected": walk(rows, blockers, True, aliases=True) if blockers else [],
    }


def changes(before, after):
    validate(before)
    validate(after)
    require(before["project"] == after["project"], "跨项目合并被阻止")
    x, y = before["items"], after["items"]
    same = x.keys() & y.keys()

    def diff(fields):
        return sorted(k for k in same if any(x[k][f] != y[k][f] for f in fields))

    updated = diff(["sha"])
    technical = diff(["role", "inputs", "span"])
    timing = before["fps"] != after["fps"] or before["length"] != after["length"]
    seeds = set(updated + technical) | set(y.keys() - x.keys())
    if timing:
        seeds.update(k for k in same if y[k]["span"])
    affected = walk(y, seeds, True) if seeds else []
    # A changed upstream invalidates every descendant still carrying old bytes,
    # including descendants of an intermediate asset that has been rebuilt.
    set_updated, technical_set = set(updated), set(technical)
    derived = {row["sha"] for row in x.values() if row["inputs"]}
    stale = [
        k
        for k in affected
        if (
            k in same
            and k not in set_updated
            and (y[k]["inputs"] or timing and y[k]["span"] or k in technical_set)
        )
        or ((k not in same or k in set_updated) and y[k]["sha"] in derived)
    ]
    affected_ranges = [
        r["span"]
        for r in [
            *(y[k] for k in affected),
            *(x[k] for k in set(x) - set(y) | set(technical)),
        ]
        if r["span"]
    ]
    return {
        "added": sorted(y.keys() - x.keys()),
        "removed": sorted(x.keys() - y.keys()),
        "moved": diff(["path"]),
        "changed": updated,
        "rewired": diff(["inputs"]),
        "terms": diff(["permit", "access", "until"]),
        "timing": timing,
        "affected": affected,
        "stale": stale,
        "reuse": sorted(set(y) - set(affected)),
        "windows": ranges(affected_ranges, max(before["length"], after["length"]))[
            "used"
        ],
    }


def inspect(root, doc):
    validate(doc)
    issues = {}
    for k, row in doc["items"].items():
        try:
            value = stable(root, row["path"])
            if value["bytes"] != row["bytes"]:
                issues[k] = "size"
            elif value["sha"] != row["sha"]:
                issues[k] = "changed"
        except FileNotFoundError:
            issues[k] = "missing"
        except (OSError, ValueError):
            issues[k] = "unsafe"
    return issues
