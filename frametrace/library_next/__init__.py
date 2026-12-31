"""93. Trace the installed workbench, not an independent list of executable tools.

The roadmap is optional, read-only evidence. Never import a module from a CSV row or
client parameter. Historical fixture status, local runs and independent acceptance
are intentionally distinct.
"""

import ast
import csv
import json
import re
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from importlib import import_module
from pathlib import Path
from unicodedata import normalize

from .. import studio_ops
from ..advisor.catalog import DOMAINS, manifest
from ..advisor.datafilm import check, choice, code, digest, rows
from ..desk import current
from ..egress8 import inspect, keys, sources
from ..power_review.common import fields
from .routes import navigation
from ..version import VERSION
from ..workbench import introduced, read_payload

ROOT = Path(studio_ops.__file__).parent
APPENDIX = (
    ROOT.parents[1] / "docs" / "roadmap-revision" / "appendix" / "工坊232-逐项回归.csv"
)
MODULE = re.compile(r"(?:v[1-5][01]\d|n[01]\d\d|x[1-6]\d\d)")
KINDS = {"all": "通用", "cad": "工业三维", "film": "影片"}
SUFFIX = r"(?:json|csv|txt|md|png|webp|jpeg|jpg|svg|zip|mp4|wav|srt|vtt|html|step|glb|obj|blend|xml|otio|pdf)"
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}\." + SUFFIX, re.IGNORECASE)

# Only include filenames confirmed at the delegated writer. Do not infer them
# from all strings passed to helpers (many of those are customer inputs).
DELEGATED = {
    "n046": ("n045.output", ("timeline.json",)),
    "v206": ("v204.deliver", ("gasket.glb", "gasket.json", "gasket.step")),
    "v408": ("v407.render", ("transition.mp4",)),
}
# Structured returns, not promises of downloadable files or a successful run.
RESULTS = {
    "n010": "下载与拒绝流水，含受众、时间与响应状态",
    "n012": "原件摘要、匹配状态及重连结果",
    "n077": "本地凭证对应的角色、有效期及权限",
    "n078": "工单版本、修订与租约状态",
    "v102": "原件许可登记前后的状态",
    "v112": "独立课程草稿与新项目编号",
    "v113": "改稿影响范围与依赖项估算",
    "v116": "本机双人复核记录与适用范围",
    "v118": "旧交接包的本机撤回结果",
    "v500": "成员角色与分工状态表",
    "v501": "工单认领、续租或释放结果",
    "v502": "模拟预算预占与可用余额",
    "v505": "本地结算或撤单后的账本状态",
    "v511": "换算后的毫米数及待确认的尺寸修改",
    "v514": "临时窗口共享时长和结束原因",
    "x404": "逐镜重建估算与锁定范围",
}


def _summary(raw):
    # Return only literal output hints: unlike arbitrary string scanning this does
    # not treat an upstream file name, source URL or user upload as a deliverable.
    exports = set()
    for node in ast.walk(ast.parse(raw)):
        if (
            isinstance(node, ast.Call)
            and getattr(node.func, "id", None) in {"dump", "write_json"}
            and len(node.args) >= 2
        ):
            v = node.args[1]
        elif (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Div)
            and getattr(node.left, "attr", None) == "out"
        ):
            v = node.right
        else:
            continue
        if (
            isinstance(v, ast.Constant)
            and type(v.value) is str
            and NAME.fullmatch(v.value)
        ):
            exports.add(v.value)
    return sorted(exports)


def _historical(path):
    if not path.is_file() or path.is_symlink():
        return {}
    with path.open(encoding="utf-8-sig", newline="") as f:
        table = {}
        for row in csv.DictReader(f):
            key = row["工具"]
            check(key not in table, "历史记录存在重复工具")
            table[key] = row
        return table


def _entry(key, mod, history, links):
    spec = mod.SPEC
    raw = Path(mod.__file__).read_bytes()
    inputs = spec["fields"]
    labels = [field["label"] for field in inputs]
    files = [f["label"] for f in inputs if f["type"] == "file"]
    decisions = [
        f["label"] for f in inputs if f["type"] == "bool" and f["default"] is False
    ]
    domains = sorted({m["domain"] for m in links})
    tags = sorted({t for a in links for t in a["tags"]})
    topic = history.get("专题名", "待关联")
    if topic != "待关联":
        tags.insert(0, topic)
    prior = history.get("历史执行状态", "未附记录")
    writer, names = DELEGATED.get(key, ("", ()))
    special = None
    if history and (
        history["名称"] != spec["title"] or history["适用类型"] != spec["kind"]
    ):
        prior = "目录已变更，待复核"
    elif history.get("本轮排程来源") == "新增专项复测窗口" and not history.get(
        "计划目标版本"
    ):
        version, state = history.get("本轮复核版本", ""), history.get("本轮执行状态")
        if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) and state in (
            "待本轮复核",
            "预留，未启动 UE",
        ):
            special = {"version": version, "state": state}
    return {
        "id": key,
        "title": spec["title"],
        "hint": spec["hint"],
        "kind": spec["kind"],
        "version": introduced(key),
        "target": history.get("计划目标版本", ""),
        "topic": topic,
        "tags": tags,
        "domains": domains,
        "actions": [{"id": m["id"], "title": m["title"]} for m in links],
        "access": {"files": files, "decisions": decisions, "external": False},
        "fields": labels,
        "output_hints": sorted(set(_summary(raw)).union(names)),
        "output_writer": writer,
        "result_hint": RESULTS.get(key, ""),
        "special_review": special,
        "source": f"frametrace/studio_ops/{key}.py",
        "source_sha256": sha256(raw).hexdigest(),
        "schema_sha256": digest(spec),
        "history": {
            "state": prior,
            "basis": history.get("主证据", "缺历史材料"),
            "count": int(history.get("历史产物数") or 0),
            "recheck": history.get("该工具专属复测设计_未执行", ""),
            "criterion": history.get("补证标准", ""),
            "ticket": history.get("建议联测工单_非原映射", ""),
        },
        "independent_acceptance": False,
    }


@lru_cache(maxsize=1)
def _catalog():
    links = defaultdict(list)
    for action in manifest()["actions"]:
        for op in action["upstream"]:
            links[op].append(action)
    history = _historical(APPENDIX)
    entries = {}
    for path in sorted(ROOT.glob("*.py")):
        key = path.stem
        if MODULE.fullmatch(key) and not path.is_symlink():
            mod = import_module(f"{studio_ops.__name__}.{key}")
            # An install without the optional internal ledger still needs search.
            row = history[key] if key in history else navigation(key, mod.SPEC)
            entries[key] = _entry(key, mod, row, links[key])
    check(bool(entries), "本机未安装工坊工具")
    meta = {
        "build": VERSION,
        "revision": digest(entries),
        "total": len(entries),
        "linked": sum(bool(r["domains"]) for r in entries.values()),
        "domains": DOMAINS,
        "kinds": KINDS,
        "history_available": bool(history),
    }
    return meta, entries


def catalog():
    meta, entries = _catalog()
    return deepcopy({**meta, "items": list(entries.values())})


def _term(s):
    check(isinstance(s, str) and len(s) <= 120, "检索词应为 120 字以内")
    return normalize("NFKC", s).casefold().strip()


@lru_cache(maxsize=1)
def _index():
    result = {}
    for k, r in _catalog()[1].items():
        parts = [
            k,
            r["title"],
            r["hint"],
            r["target"] or "待关联",
            r["result_hint"],
            r["output_writer"],
            *((r["special_review"] or {}).values()),
            r["version"],
            KINDS[r["kind"]],
            *r["tags"],
            *r["fields"],
            *r["output_hints"],
            *(DOMAINS[x] for x in r["domains"]),
            *(v for a in r["actions"] for v in (a["id"], a["title"])),
        ]
        result[k] = tuple(normalize("NFKC", x).casefold() for x in parts)
    return result


def _audit_input(key, values):
    # Compare with only built-in defaults, after validation. No module.run invocation.
    mod = import_module(f"{studio_ops.__name__}.{key}")
    spec = mod.SPEC
    expected = {f["key"]: f["default"] for f in spec["fields"] if f["type"] != "file"}
    _, encoded = read_payload(mod, values, {})
    actual = json.loads(encoded)
    changed = [
        f["label"]
        for f in spec["fields"]
        if f["type"] != "file" and actual.get(f["key"]) != expected[f["key"]]
    ]
    return {"id": key, "changed": changed, "executed": False}


def examples():
    return {
        93: {
            "query": "流向",
            "domain": "plant",
            "kind": "",
            "tag": "",
            "version": "",
            "compare": ["v108", "n026"],
            "draft": None,
        }
    }


def run(n: int, data: dict) -> dict:
    check(type(n) is int and n == 93, "请选择工具库")
    fields(data, "query domain kind tag version compare draft", "revision")
    try:
        meta, entries = _catalog()
        check(
            data.get("revision", meta["revision"]) == meta["revision"],
            "目录已更新，请重新读取",
        )
        keys = [code(x) for x in rows(data["compare"], 0, 3)]
        check(
            len(set(keys)) == len(keys) and set(keys) <= entries.keys(),
            "工具重复或未安装",
        )
        words = _term(data["query"]).split()
        kind = choice(data["kind"], KINDS) if data["kind"] != "" else ""
        domain = (
            choice(data["domain"], (*DOMAINS, "unlinked"))
            if data["domain"] != ""
            else ""
        )
        tag, version = (_term(data[k]) for k in ("tag", "version"))
        matches = []
        for k, terms in _index().items():
            r = entries[k]
            if kind and kind != r["kind"]:
                continue
            if domain == "unlinked":
                if r["domains"]:
                    continue
            elif domain and domain not in r["domains"]:
                continue
            if tag and tag not in {_term(t) for t in r["tags"]}:
                continue
            if version and version not in (
                _term(r["version"]),
                _term(r["target"] or "待关联"),
            ):
                continue
            if all(any(w in term for term in terms) for w in words):
                matches.append(k)
        audit = None
        if data["draft"] is not None:
            draft = fields(data["draft"], "id values")
            key = code(draft["id"])
            check(key in keys, "请先加入比较，再核对输入")
            audit = _audit_input(key, draft["values"])
        return {
            "state": "review" if matches else "empty",
            "issues": [],
            "scope": "只读索引。行业依现有动作的直接引用，空白部分未推断。历史夹具和输入差异均不证明真实覆盖或授权。",
            "independent_acceptance": False,
            "revision": meta["revision"],
            "total": meta["total"],
            "count": len(matches),
            "matches": [{"id": k, "title": entries[k]["title"]} for k in matches],
            "comparison": [deepcopy(entries[k]) for k in keys],
            "draft": audit,
        }
    except (
        KeyError,
        IndexError,
        AttributeError,
        TypeError,
        RecursionError,
        OverflowError,
    ) as exc:
        raise ValueError("请核对筛选条件与草稿格式") from exc


def _mode(op, values):
    mod = import_module(f"{studio_ops.__name__}.{op}")
    file_keys = {f["key"] for f in mod.SPEC["fields"] if f["type"] == "file"}
    if file_keys.intersection(values):
        return "file"
    try:
        _, expected = read_payload(mod, {}, {})
    except ValueError:
        return "unknown"
    if set(values) != set(json.loads(expected)):
        return "unknown"
    return "default" if values == json.loads(expected) else "modified"


def activity(store, pid, v):
    """Project-specific inspection. No material bytes, names, literal inputs or report text."""
    _, project = store.read(pid, v)
    meta, entries = _catalog()
    result = {
        "pid": pid,
        "v": v,
        "kind": project.kind,
        "revision": meta["revision"],
        "records": {},
    }
    with store.tx() as db:
        current(db, pid, v)
        check(
            not db.execute(
                "SELECT 1 FROM desk_archive WHERE pid=? AND archived=1", (pid,)
            ).fetchone(),
            "工程已归档",
        )
        check(not inspect(db, keys(project), []), "工程材料受限")
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='studio_run'"
        ).fetchone():
            return result
        last = db.execute(
            """
            SELECT op, count(*) AS runs, max(seq) AS seq FROM studio_run
            WHERE pid=? AND v=? GROUP BY op
        """,
            (pid, v),
        ).fetchall()
        for item in last:
            op = item["op"]
            if op not in entries:
                continue
            data = db.execute(
                """SELECT rid,inputs,files,version,saved,
                json_extract(result,'$.data.source_hashes') as source_hashes,
                json_extract(result,'$.data.until') as until_date
                FROM studio_run WHERE pid=? AND v=? AND op=? AND seq=?""",
                (pid, v, op, item["seq"]),
            ).fetchone()
            if data is None:
                continue
            values = json.loads(data["inputs"])
            files = json.loads(data["files"])
            record = {
                "rid": data["rid"],
                "inputs": values,
                "files": files,
                "result": {
                    "data": {
                        "source_hashes": json.loads(data["source_hashes"])
                        if isinstance(data["source_hashes"], str)
                        and data["source_hashes"].startswith("[")
                        else [],
                        "until": data["until_date"],
                    }
                },
            }
            if inspect(db, *sources(db, record)):
                result["records"][op] = {"mode": "restricted"}
                continue
            result["records"][op] = {
                "mode": _mode(op, values),
                "runs": item["runs"],
                "version": data["version"],
                "saved": data["saved"],
                "files": len(files),
            }
    return result


def attach(app, get_store):
    @app.get("/api/library/catalog")
    def installed():
        return catalog()

    @app.get("/api/library/{pid}/{v}/activity")
    def project_activity(pid: str, v: int):
        return activity(get_store(), pid, v)
