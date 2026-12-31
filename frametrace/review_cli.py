"""Offline examples and loopback-only CLI for the project-bound review API."""

import argparse
import http.client
import json
import re
import sys

from .review_lab import LIMIT, group, parse


def main(args=None):
    parser = argparse.ArgumentParser(
        description="本机专项复核，仅读取示例或调用本机工作台，不发起订单。"
    )
    parser.add_argument("number", type=int)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--example", action="store_true", help="输出可编辑示例")
    mode.add_argument("--input", help="输入 JSON 文件或 - 从标准输入读取")
    parser.add_argument("--project", help="工作台工程编号")
    parser.add_argument("--revision", type=int)
    parser.add_argument("--port", type=int, default=8826)
    parser.add_argument("--historical", action="store_true", help="使用历史工单编号")
    a = parser.parse_args(args)
    try:
        module = group(a.number, a.historical)
        if a.example:
            print(
                json.dumps(
                    module.examples()[a.number],
                    ensure_ascii=False,
                    indent=2,
                    allow_nan=False,
                )
            )
            return 0
        if (
            not re.fullmatch("[0-9a-f]{32}", a.project or "")
            or not a.revision
            or a.revision < 1
            or not 1 <= a.port <= 65535
        ):
            parser.error("指定本机工程编号 --project、正修订号 --revision 和有效端口")
        if a.input == "-":
            raw = sys.stdin.buffer.read(LIMIT + 1)
        else:
            with open(a.input, "rb") as stream:
                raw = stream.read(LIMIT + 1)
        parse(raw)
        query = "?historical=true" if a.historical else ""
        conn = http.client.HTTPConnection("127.0.0.1", a.port, timeout=90)
        try:
            conn.request(
                "POST",
                f"/api/review/{a.project}/{a.revision}/{a.number}{query}",
                body=raw,
                headers={"content-type": "application/json", "x-frametrace": "local"},
            )
            r = conn.getresponse()
            body = r.read(40 * 1024**2 + 1)
            if len(body) > 40 * 1024**2:
                raise ValueError("报告超过限制")
            data = json.loads(body)
            if r.status != 200:
                print(data.get("detail", "工作台拒绝请求"), file=sys.stderr)
                return 3
            from hashlib import sha256

            if not (
                data["pid"] == a.project
                and data["v"] == a.revision
                and data["number"] == a.number
                and data["historical"] is a.historical
                and data["input_sha256"] == sha256(raw).hexdigest()
                and data["submission"] is False
                and data["independent_acceptance"] is False
            ):
                raise ValueError("回执不匹配")
            print(json.dumps(data, ensure_ascii=False))
            return 4 if data["result"]["state"] == "blocked" else 0
        finally:
            conn.close()
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        print(str(e), file=sys.stderr)
        return 2
    except (OSError, http.client.HTTPException):
        print("无法读取文件或连接本机镜证工作台", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
