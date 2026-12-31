"""Local ordered pipelines. Bind previous data into later inputs without evaluating code."""

from __future__ import annotations

import base64
import re
from copy import deepcopy
from pathlib import Path

from ..production_lab import core
from . import execute, feature
from .packages import MAX_BYTES, bundle, verify

MAX_FLOW = 64 * core.MIB
MAX_INPUT = 8 * core.MIB
FORMAT = "frametrace.flow.1"


def require(value, message="请核对流程字段或顺序"):
    if not value:
        raise ValueError(message)


def read_file(path: Path, limit=MAX_BYTES):
    require(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= limit,
        "输入应为限额内的常规文件",
    )
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) <= limit)
    return data


def operation(step):
    if type(step) is not int:
        raise ValueError("工序编号必须为整数")
    if step < 251:
        return core.feature(step), core.execute
    return feature(step), execute


def _path(value, path):
    for field in path:
        if (
            type(value) is list
            and re.fullmatch(r"0|[1-9][0-9]{0,4}", field)
            and int(field) < len(value)
        ):
            value = value[int(field)]
        elif type(value) is dict and field in value:
            value = value[field]
        else:
            raise ValueError("上游结果字段或列表位置不存在")
    return value


def _resolve(value, prior, budget, depth=0):
    require(depth <= 28, "绑定层级过深")
    if type(value) is dict and "$join" in value:
        parts = value["$join"]
        require(
            len(value) == 1 and type(parts) is list and 1 <= len(parts) <= 40,
            "拼接内容须为有界文字列表",
        )
        resolved = [_resolve(x, prior, budget, depth + 1) for x in parts]
        require(all(type(x) is str for x in resolved), "文字拼接只能引用文字字段")
        return "".join(resolved)
    if type(value) is dict and "$from" in value:
        src = value["$from"]
        require(
            len(value) == 1 and type(src) is str and len(src) <= 240, "绑定表达式无效"
        )
        name, _, path = src.partition(".")
        require(name in prior, "只能绑定已运行的前序节点")
        inputs, report, files = prior[name]
        prefix, _, tail = path.partition(".")
        if prefix == "file":
            require(
                tail in files and len(files[tail]) <= core.INPUT_LIMIT,
                "缺少附件或附件过大",
            )
            output = base64.b64encode(files[tail]).decode()
        else:
            require(
                prefix in ("data", "inputs") and tail,
                "绑定仅可读取 data、inputs 或 file 下的内容",
            )
            output = _path(
                inputs if prefix == "inputs" else report["data"], tail.split(".")
            )
        budget[0] -= len(core.encode(output, core.INPUT_LIMIT))
        require(budget[0] >= 0, "绑定内容超过 2 MiB")
        return deepcopy(output)
    if type(value) is dict:
        return {k: _resolve(v, prior, budget, depth + 1) for k, v in value.items()}
    if type(value) is list:
        return [_resolve(v, prior, budget, depth + 1) for v in value]
    return value


def plan(doc):
    require(
        type(doc) is dict
        and doc.keys() == {"format", "nodes"}
        and doc["format"] == FORMAT
    )
    nodes = doc["nodes"]
    require(
        type(nodes) is list and 1 <= len(nodes) <= 24, "每条流程应含 1 至 24 个节点"
    )
    seen = set()
    for node in nodes:
        require(type(node) is dict and node.keys() == {"id", "step", "inputs"})
        key = node["id"]
        require(
            type(key) is str
            and re.fullmatch("[a-z][a-z0-9_]{0,31}", key)
            and key not in seen,
            "节点名应为唯一小写标识",
        )
        seen.add(key)
        operation(node["step"])
        require(type(node["inputs"]) is dict, "输入应为参数对象")
    return nodes


def run_flow(doc: dict, folder: Path, *, observe=None):
    """Compute all steps first, then publish into a new directory only."""
    if folder.exists() or folder.is_symlink():
        raise FileExistsError("输出位置已存在，请另选新目录")
    nodes = plan(doc)
    payload = {"flow.json": core.encode(doc, MAX_INPUT)}
    prior = {}
    rows = []
    total = 0
    for i, node in enumerate(nodes, 1):
        name, step = node["id"], node["step"]
        task, run = operation(step)
        try:
            inputs = _resolve(node["inputs"], prior, [core.INPUT_LIMIT])
            report, files = run(task, inputs)
            if observe is not None:
                observe(step, inputs, report, files)
            raw, pin = bundle(inputs, report, files)
            verify(raw, pin)
        except ValueError as err:
            raise ValueError(f"节点 {name}（{step}）· {err}") from err
        total += (
            len(raw)
            + sum(map(len, files.values()))
            + len(core.encode(report, core.DATA_LIMIT + 256))
            + len(core.encode(inputs))
        )
        require(total <= MAX_FLOW, "流程累计输出超过 64 MiB，请拆分运行")
        prior[name] = inputs, report, files
        dest = f"{i:02d}-{name}-{step}.zip"
        payload[dest] = raw
        rows.append(
            {
                "id": name,
                "step": step,
                "summary": report["summary"],
                "file": dest,
                "manifest_sha256": pin,
                "sha256": core.sha(raw),
                "catalog": report["catalog"],
                "input_sha256": report["input_sha256"],
                "result_sha256": report["result_sha256"],
            }
        )
    record = {
        "format": FORMAT,
        "flow_sha256": core.sha(payload["flow.json"]),
        "nodes": rows,
        "independent_acceptance": False,
        "published": False,
    }
    payload["index.json"] = core.encode(record)
    folder.mkdir(mode=0o700, exist_ok=False)
    written = []
    try:
        for k, v in payload.items():
            with (folder / k).open("xb") as f:
                written.append(folder / k)
                f.write(v)
    except OSError:
        for p in written:
            p.unlink(missing_ok=True)
        if not any(folder.iterdir()):
            folder.rmdir()
        raise
    return {"index_sha256": core.sha(payload["index.json"]), **record}


def verify_flow(folder: Path, pin):
    require(folder.is_dir() and not folder.is_symlink(), "请提供原始流程目录")
    raw = read_file(folder / "index.json", core.DATA_LIMIT)
    require(core.sha(raw) == pin, "流程清单与留存指纹不符")
    index = core.parse(raw, core.DATA_LIMIT)
    doc = read_file(folder / "flow.json", MAX_INPUT)
    require(
        index["format"] == FORMAT
        and index["independent_acceptance"] is False
        and index["published"] is False
        and core.sha(doc) == index["flow_sha256"]
    )
    items = plan(core.parse(doc, MAX_INPUT))
    require(len(items) == len(index["nodes"]))
    expected = {"flow.json", "index.json"}
    total = 0
    current = True
    for n, (item, rec) in enumerate(zip(items, index["nodes"], strict=True), 1):
        name = f"{n:02d}-{item['id']}-{item['step']}.zip"
        expected.add(name)
        require(
            rec["file"] == name
            and item["id"] == rec["id"]
            and item["step"] == rec["step"]
        )
        result = verify(read_file(folder / name), rec["manifest_sha256"])
        require(
            result["sha256"] == rec["sha256"]
            and result["step"] == item["step"]
            and all(
                result[k] == rec[k]
                for k in ("input_sha256", "result_sha256", "summary", "catalog")
            ),
            "节点文件已替换",
        )
        current = current and result["catalog_matches"]
        total += result["files_verified"]
    require({x.name for x in folder.iterdir()} == expected, "流程目录缺件或多件")
    return {
        "nodes": len(items),
        "files_verified": total,
        "catalog_matches": current,
        "independent_acceptance": False,
        "published": False,
    }
