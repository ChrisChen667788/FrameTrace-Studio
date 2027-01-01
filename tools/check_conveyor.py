"""Verify belt speed logs and emit a read-only per-frame tracking proposal."""

import argparse
import csv
import json
import re
from pathlib import Path

from frametrace.cg_gate import load_strict
from frametrace.cg_render import checked_volume
from frametrace.fusion import sha
from frametrace.industrial_review import run
from frametrace.industrial_review.common import ident, need


def evaluate(project, telemetry):
    data = load_strict(project)
    project_pin = sha(project)
    need(data == load_strict(project), "线路文件已变化")
    need(
        type(data.get("telemetry")) is dict and "samples" not in data["telemetry"],
        "请输入未内嵌测点的工序 24 参数",
    )
    need(
        telemetry.is_file()
        and not telemetry.is_symlink()
        and 0 < telemetry.stat().st_size < 8_000_000,
        "需本地测速 CSV",
    )
    pin = sha(telemetry)
    rows = {}
    with telemetry.open("r", encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, strict=True)
        need(next(reader, None) == ["leg", "ms", "m_s"], "需 leg,ms,m_s 三列")
        for i, r in enumerate(reader, 1):
            need(
                i <= 50000
                and len(r) == 3
                and re.fullmatch(r"[0-9]{1,8}", r[1])
                and re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,9})?", r[2]),
                "测速行越界或格式异常",
            )
            rows.setdefault(ident(r[0]), []).append(
                {"ms": int(r[1]), "m_s": float(r[2])}
            )
    data["telemetry"]["samples"] = rows
    result = run(24, data)
    need(
        sha(telemetry) == pin and sha(project) == project_pin, "测速或线路文件发生改变"
    )
    result["logger_sha256"] = pin
    result["project_sha256"] = project_pin
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("telemetry", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    root = checked_volume()
    if (
        not root
        or args.output.resolve() != args.output
        or root / "projects" not in args.output.parents
    ):
        p.error("请使用工作盘项目内的新文件")
    result = evaluate(args.project, args.telemetry)
    with args.output.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(result["state"], len(result["segments"]), len(result["alerts"]))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
