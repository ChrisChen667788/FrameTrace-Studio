"""Bounded ordered DAG validation and offline, civil-time batch replay."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from ..advisor.runner import resolve
from ..pipeline_registry.guard import digest, need
from .common import fields, name, number, outcome, vector


def medium(m):
    fields(m, "mime colour fps timecode")
    need(
        m["mime"] in ("image/png", "video/mp4", "video/quicktime")
        and m["colour"] in ("sRGB", "Rec709", "ACEScg"),
        "色彩或类型不兼容",
    )
    fps = number(m["fps"], 1, 120)
    tc = vector(m["timecode"], 4, 4)
    for value, cap in zip(tc, (23, 59, 59, fps - 1)):
        number(value, 0, cap)
    return m


def graph(d):
    fields(d, "nodes", ["cache"])
    prior = {}
    cache = d.get("cache", {})
    need(type(cache) is dict, "缓存必须为字典")
    reuse = []
    rebuild = []
    keys = {}
    budget = [65536]
    for row in vector(d["nodes"], 256, 1):
        fields(row, "id revision inputs output")
        key = name(row["id"])
        number(row["revision"], 1)
        need(key not in prior, "节点编号重复")
        deps = []
        for edge in vector(row["inputs"], 16):
            fields(edge, "node field expected")
            parent = name(edge["node"])
            path = vector(edge["field"], 8, 1)
            got = resolve({"$from": parent, "path": path}, prior, budget)
            want = medium(edge["expected"])
            need(got == want, "上游媒体、色彩、帧率或时间码不符")
            deps.append(keys[parent])
        prior[key] = {"tracks": [medium(row["output"])]}
        keys[key] = digest([row, deps])
        (reuse if keys[key] == cache.get(key) else rebuild).append(key)
    return outcome("流程边与中间缓存复核", cache=keys, reuse=reuse, rebuild=rebuild)


def _timestamp(job):
    zone = job["zone"]
    need(
        zone
        in (
            "America/New_York",
            "America/Los_Angeles",
            "Asia/Shanghai",
            "Europe/London",
            "Europe/Berlin",
            "UTC",
        ),
        "请选择工作区时区",
    )
    local = datetime.strptime(job["local"], "%Y-%m-%d %H:%M")
    aware = local.replace(tzinfo=ZoneInfo(zone), fold=number(job["fold"], 0, 1))
    utc = aware.astimezone(UTC)
    back = utc.astimezone(aware.tzinfo)
    need(
        back.replace(tzinfo=None) == local and back.fold == aware.fold,
        "不存在的本地时间或重复时段选择有误",
    )
    return utc.isoformat()


def replay(d):
    fields(d, "jobs events")
    jobs = {}
    unique = set()
    for row in vector(d["jobs"], 512, 1):
        fields(row, "id series zone local fold after")
        key = name(row["id"])
        series = name(row["series"])
        deps = vector(row["after"], 16)
        need(
            key not in jobs
            and len(set(deps)) == len(deps)
            and all(p in jobs for p in deps),
            "任务重复或前置关系错误",
        )
        utc = _timestamp(row)
        need((series, utc) not in unique, "同一周期存在重复实例")
        unique.add((series, utc))
        jobs[key] = {"utc": utc, "status": "queued", "after": deps, "attempt": 0}
    seen = {}
    transitions = {
        "start": ({"queued"}, "running"),
        "done": ({"running"}, "done"),
        "review": ({"running"}, "review"),
        "fail": ({"running"}, "error"),
        "pause": ({"queued", "running"}, "paused"),
        "resume": ({"paused", "error"}, "queued"),
        "cancel": ({"paused", "queued", "error", "running", "review"}, "cancelled"),
    }
    for e in vector(d["events"], 3000):
        fields(e, "event id op")
        uid = name(e["event"])
        if uid in seen:
            need(seen[uid] == e, "事件标识复用冲突")
            continue
        seen[uid] = e
        key = e["id"]
        need(key in jobs and e["op"] in transitions, "任务或操作未登记")
        job = jobs[key]
        allowed, target = transitions[e["op"]]
        need(job["status"] in allowed, "当前状态不允许该操作")
        if target == "running":
            need(
                all(jobs[k]["status"] == "done" for k in job["after"]),
                "依赖未完成，禁止执行",
            )
            job["attempt"] += 1
        job["status"] = target
    paused = []
    for key, job in jobs.items():
        if job["status"] == "queued" and any(
            jobs[k]["status"] != "done" for k in job["after"]
        ):
            job["status"] = "waiting"
        if job["status"] in ("error", "waiting", "review", "paused", "cancelled"):
            paused.append(key)
    return outcome(
        "时区与局部暂停回放",
        ["存在中止或待复核节点"] if paused else [],
        jobs=jobs,
        events=len(seen),
        held=paused,
        scheduled=False,
    )


def examples():
    m = {"mime": "video/mp4", "colour": "Rec709", "fps": 25, "timecode": [0, 0, 0, 0]}
    a = {"id": "a", "revision": 1, "inputs": [], "output": m}
    b = {
        "id": "b",
        "revision": 1,
        "inputs": [
            {
                "node": "a",
                "field": ["tracks", 0],
                "expected": {**m, "timecode": [0] * 4},
            }
        ],
        "output": {**m, "timecode": [0] * 4},
    }
    job = {
        "local": "2026-11-01 01:30",
        "zone": "America/New_York",
        "fold": 0,
        "series": "mine",
        "id": "a",
        "after": [],
    }
    return {
        76: {"nodes": [a, b]},
        77: {
            "jobs": [job, job | {"id": "b", "after": ["a"], "fold": 1}],
            "events": [
                {"event": "e1", "id": "a", "op": "start"},
                {"event": "e2", "id": "a", "op": "done"},
            ],
        },
    }
