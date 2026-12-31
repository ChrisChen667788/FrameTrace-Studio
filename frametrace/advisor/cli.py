"""Local JSON work-order client. Run with python -m frametrace.advisor.cli."""

import argparse
import http.client
import json
import os
import re
import sys
from pathlib import Path

INPUT_LIMIT = 900_000
RESPONSE_LIMIT = 16_000_000
_ACTION = re.compile("[a-z][a-z0-9_]{1,63}")
_ID = re.compile("[a-f0-9]{32}")


class OrderError(Exception):
    """Errors safe to report to a batch runner, without raw inputs or response bodies."""


def _object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise OrderError("JSON 包含重复键")
        obj[key] = value
    return obj


def _encode(body):
    return json.dumps(
        body, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _parse(raw, limit):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    if len(raw) > limit:
        raise OrderError("JSON 数据过大，请拆分任务")
    obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_object)
    if type(obj) is not dict:
        raise OrderError("须提供 JSON 对象")
    _encode(obj)  # reject non-finite numbers and invalid Unicode
    return obj


def _post(endpoint, payload):
    # Direct loopback connection. No redirects, retries or system HTTP proxy.
    client = http.client.HTTPConnection("127.0.0.1", 8826, timeout=45)
    try:
        client.request(
            "POST",
            endpoint,
            body=_encode(payload),
            headers={
                "X-FrameTrace": "local",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        response = client.getresponse()
        if response.status != 200:
            raise OrderError(
                f"本机服务未完成请求，HTTP {int(response.status)}。请核对工作台记录"
            )
        if (
            response.getheader("Content-Type", "").partition(";")[0].strip().lower()
            != "application/json"
        ):
            raise OrderError("本机服务响应格式不符")
        return _parse(response.read(RESPONSE_LIMIT + 1), RESPONSE_LIMIT)
    finally:
        client.close()


def _valid(value):
    if not value:
        raise OrderError("工作单、项目修订或服务回执不符合约定")


def _export(path, report):
    # Create a new private file atomically with respect to other writers.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(_encode(report) + b"\n")


def _execute_order(pid, revision, order, run, demo, export):
    _valid(isinstance(pid, str) and _ID.fullmatch(pid))
    _valid(type(revision) is int and 1 <= revision < 2**63)
    _valid(
        type(order) is dict
        and order.keys() <= {"task", "demo", "inputs", "manual", "scene"}
    )
    _valid(type(run) is bool and type(demo) is bool)
    _valid(type(order.get("task")) is str and order["task"].strip())
    _valid(
        type(order.get("demo", False)) is bool and type(order.get("inputs", {})) is dict
    )
    _valid(not (demo and order.get("demo") is False))
    body = {**order, "demo": demo or order.get("demo", False)}
    if body["demo"] and body.get("inputs"):
        raise OrderError("样例不能混用本机材料")
    _valid(len(_encode(body)) <= INPUT_LIMIT)
    if export is not None:
        destination = Path(export)
        if os.path.lexists(destination) or not destination.parent.is_dir():
            raise OrderError("请指定已有目录下的新文件，不能覆盖原件")
    endpoint = f"/api/advisor/{pid}/{revision}"
    response = _post(endpoint + "/plan", body)
    status = response["status"]
    _valid(status in ("ask", "blocked", "matched", "needs_input"))
    context = response["context"]
    _valid(
        context["pid"] == pid and type(context["v"]) is int and context["v"] == revision
    )
    _valid(response["demo"] is body["demo"])
    _valid(type(response["steps"]) is list)
    ids = []
    for step in response["steps"]:
        key = step["id"]
        _valid(_ACTION.fullmatch(key) and key not in ids)
        ids.append(key)
    report = {
        "phase": "plan",
        "status": status,
        "pid": pid,
        "revision": revision,
        "demo": body["demo"],
        "plan": response,
    }
    if run and status == "matched":
        _valid(ids and re.fullmatch("[a-f0-9]{64}", response["token"]))
        _valid(
            all(
                s.get("missing") == []
                and not s.get("blocked")
                and not s.get("restricted")
                for s in response["steps"]
            )
        )
        _valid(not response.get("restricted") and not response.get("blocked"))
        if body.get("manual"):
            _valid(body["manual"] == ids)
        if not body["demo"]:
            _valid(set(body.get("inputs", {})) == set(ids))
            _valid(all(type(value) is dict for value in body["inputs"].values()))
        row = _post(endpoint + "/execute", {"body": body, "token": response["token"]})
        data = row["result"]["data"]
        _valid(
            row["pid"] == pid
            and row["v"] == revision
            and row["op"] == "x602"
            and _ID.fullmatch(row["rid"])
        )
        _valid(
            data["context"] == context
            and data["demo"] is body["demo"]
            and data["signature"] == response["token"]
        )
        steps = data["steps"]
        _valid(
            [s["id"] for s in steps] == ids
            and all(
                s["status"] in ("ok", "invalid", "review", "skipped") for s in steps
            )
        )
        _valid(all(s["status"] != "ok" or s["output"]["ok"] is True for s in steps))
        report.update(
            phase="execute",
            status="ok" if all(s["status"] == "ok" for s in steps) else "review",
            rid=row["rid"],
            result=data,
        )
    if export is not None:
        _export(destination, report)
    return report


def submit(pid, revision, order, *, run=False, demo=False, export=None):
    """Plan a work order, and optionally run a matched plan against the same revision."""
    try:
        return _execute_order(pid, revision, order, run, demo, export)
    except OrderError:
        raise
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        raise OrderError("请核对工作单、工作台运行记录及导出目录。未自动重试") from None


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise OrderError("参数不合法，请用 --help 查看用法")


def main(argv=None):
    parser = _Parser(
        description="向已运行的本机镜证工作台提交制作工作单", allow_abbrev=False
    )
    parser.add_argument(
        "file", nargs="?", default="-", help="UTF-8 JSON 文件，默认从标准输入读取"
    )
    parser.add_argument("--project", required=True, help="工程编号")
    parser.add_argument("--revision", required=True, type=int, help="当前修订号")
    parser.add_argument("--run", action="store_true", help="计划匹配且材料齐全时执行")
    parser.add_argument(
        "--demo", action="store_true", help="使用内置样例，禁止混入项目材料"
    )
    parser.add_argument("--export", help="本地完整回执的新文件路径")
    try:
        args = parser.parse_args(argv)
        if args.file == "-":
            raw = getattr(sys.stdin, "buffer", sys.stdin).read(INPUT_LIMIT + 1)
        else:
            with Path(args.file).open("rb") as stream:
                raw = stream.read(INPUT_LIMIT + 1)
        record = submit(
            args.project,
            args.revision,
            _parse(raw, INPUT_LIMIT),
            run=args.run,
            demo=args.demo,
            export=args.export,
        )
        # Standard output is suitable for logs. Full output requires opt-in.
        public = {k: v for k, v in record.items() if k not in {"plan", "result"}}
        public["actions"] = [s["id"] for s in record["plan"]["steps"]]
        print(_encode(public).decode("utf-8"))
        return {
            "matched": 0,
            "ok": 0,
            "ask": 3,
            "needs_input": 3,
            "blocked": 3,
            "review": 4,
        }[record["status"]]
    except OrderError as exc:
        print(exc, file=sys.stderr)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError):
        print("读取工作单或写入回执失败，请核对输入和本机记录", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
