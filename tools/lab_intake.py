"""Pack a self-contained offline worksheet. Operator notes never authorize a release."""

from __future__ import annotations

import argparse
import base64
import io
import json
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
from frametrace.production_lab.__main__ import package, verify
from frametrace.production_lab.core import DATA_LIMIT, parse, registry, revision, sha
from tools.production_lab_plan import PLAN, REVIEWS

ROLES = (
    "制图与采购",
    "工程与计量",
    "机械装配",
    "选矿工艺",
    "电力计量",
    "剪辑交接",
    "摄影与标定",
    "动效审片",
    "母语审听",
    "声音监制",
    "数据负责人",
    "企业业务与身份",
    "盲评主持与财务",
    "异机接手",
    "原件保管与独立审查",
)
SCHEMA = "frametrace.lab.observations.v1"
STATUS = ("draft", "pass", "issue", "missing")
BLOCKS = ("positive", "negative", "rollback", "field")
LIMIT = 8 * 1024 * 1024


def require(ok, message):
    if not ok:
        raise ValueError(message)


def scope():
    require(PLAN.is_file() and not PLAN.is_symlink(), "找不到冻结的逐项计划")
    return {"catalog": revision(), "plan": sha(PLAN.read_bytes())}


def check_submission(doc):
    return check_records(doc, SCHEMA, scope(), registry())


def check_records(doc, schema, expected_scope, tools):
    require(
        type(doc) is dict
        and set(doc) == {"format", "scope", "records", "independent_acceptance"}
        and doc["format"] == schema
        and doc["independent_acceptance"] is False,
        "仅接收未签字的现场复核记录",
    )
    require(doc["scope"] == expected_scope, "记录所属计划或代码不符")
    table = doc["records"]
    require(type(table) is dict and len(table) <= len(tools), "条目数量不符")
    counts = dict.fromkeys(STATUS, 0)
    for key, r in table.items():
        require(
            type(key) is str and re.fullmatch(r"[0-9]{3}", key) and int(key) in tools,
            f"编号超出 {min(tools)}–{max(tools)}",
        )
        require(
            isinstance(r, dict)
            and set(r)
            == {
                "status",
                "reviewer",
                "environment",
                "notes",
                "reference",
                "hash",
                "seconds",
                "checks",
            },
            "记录字段不完整",
        )
        require(type(r["seconds"]) is int and 0 <= r["seconds"] <= 8640000, "计时无效")
        require(r["status"] in STATUS, "不支持的观察结果")
        for field, limit in [
            ("reviewer", 48),
            ("environment", 160),
            ("notes", 2400),
            ("reference", 240),
            ("hash", 64),
        ]:
            require(
                type(r[field]) is str
                and len(r[field]) <= limit
                and "\x00" not in r[field],
                "文字长度或内容不符",
            )
        require(
            not r["hash"] or re.fullmatch("[0-9a-f]{64}", r["hash"]), "附件指纹格式错误"
        )
        require(
            isinstance(r["checks"], dict)
            and set(r["checks"]) == set(BLOCKS)
            and all(type(x) is bool for x in r["checks"].values()),
            "核对标记不符",
        )
        if r["status"] == "pass":
            require(
                all(r["checks"].values())
                and all(
                    r[k].strip()
                    for k in ("reviewer", "environment", "notes", "reference", "hash")
                ),
                "现场符合记录缺少核查项、人员或原件依据",
            )
        if r["status"] in ("issue", "missing"):
            require(r["notes"].strip(), "请记录异常或缺少的材料")
        counts[r["status"]] += 1
    return {
        "records": len(table),
        "unstarted": len(tools) - len(table),
        "observations": counts,
        "independent_acceptance": False,
        "scope": expected_scope,
    }


def blob(data):
    return base64.b64encode(data).decode("ascii")


def sample_video(folder):
    if not folder:
        return "", None
    raw = (folder / "fluorite.mp4").read_bytes()
    proof = parse((folder / "probe.json").read_bytes())
    body = (folder / "lesson" / "sources.json").read_bytes()
    require(
        proof["sample_only"] is True
        and proof["independent_acceptance"] is False
        and proof["sha256"] == sha(raw)
        and len(raw) <= 32 * 1024**2
        and sha(body) == proof["sources"],
        "演练样片或原始记录有变化",
    )
    info = parse(body)["balance"]
    base = folder / "lesson" / "balance"
    require(verify(base, info["manifest_sha256"])["step"] == 134, "样片衡算输入不符")
    return blob(raw), parse((base / "input.json").read_bytes())


def sample_files(feature, inputs):
    """Run once. Package the original CLI bytes, including 1.0 and STEP metadata."""
    with TemporaryDirectory(prefix="ft-worksheet-") as root:
        folder = Path(root) / str(feature.step)
        receipt = package(feature, inputs, folder)
        pin = receipt["manifest_sha256"]
        require(verify(folder, pin)["catalog_matches"], "演练工具版本变化")
        contents = {p.name: p.read_bytes() for p in sorted(folder.iterdir())}
    buf = io.BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as z:
        for name, raw in contents.items():
            z.writestr(name, raw)
    result = contents["result.json"]
    return {
        "report": parse(result, DATA_LIMIT + 256),
        "inputs": inputs,
        "original": {
            "inputs": contents["input.json"].decode(),
            "outputs": result.decode(),
        },
        "pin": pin,
        "bundle": blob(buf.getvalue()),
        "attachments": {
            k: blob(v)
            for k, v in contents.items()
            if k not in ("input.json", "result.json", "manifest.json")
        },
    }


def prepare(lesson=None, findings=None):
    movie, example = sample_video(lesson)
    entries = []
    for i, f in registry().items():
        d = f.describe()
        group = d["group"]
        conf = REVIEWS[group]
        inputs = example if i == 134 and example else f.example
        samples = sample_files(f, inputs)
        result = samples["report"]
        if i == 134 and example:
            filmed = parse((lesson / "lesson/balance/result.json").read_bytes())
            require(
                filmed["data"] == result["data"] and not result["data"]["failed"],
                "演练分流与复算不符",
            )
        entry = {
            k: d[k]
            for k in (
                "step",
                "title",
                "goal",
                "family",
                "group",
                "target",
                "acceptance",
                "negative",
            )
        }
        entry.update(
            role=ROLES[(i - 101) // 10],
            rollback=conf.undo,
            external=conf.pending,
            **samples,
        )
        if findings:
            entry["probe"] = findings[i]
        entries.append(entry)
    return {"scope": scope(), "format": SCHEMA, "items": entries, "film": movie}


def review_rows(folder):
    if folder is None:
        return None
    report = parse((folder / "observations.json").read_bytes(), LIMIT)
    require(report["scope"] == scope(), "本机复验与当前工具不匹配")
    found = {}
    for row in report["rows"]:
        i = row["step"]
        require(
            type(i) is int
            and i in registry()
            and i not in found
            and type(row["passed"]) is bool
            and all(
                isinstance(row[k], str) and 0 < len(row[k]) <= 12000
                for k in ["test", "actual"]
            ),
            "额外技术复验记录无效",
        )
        found[i] = {k: row[k] for k in ["test", "actual", "passed"]}
    require(len(found) == 150, "额外技术复验未覆盖全部目标")
    return found


def build(dest, lesson=None, findings=None):
    data = prepare(lesson, review_rows(findings))
    return write_page(dest, data)


def write_page(dest, data):
    base = Path(__file__).with_name("lab_intake.html").read_text(encoding="utf-8")
    require(base.count("%%PAYLOAD%%") == 1, "缺少复核模板")
    payload = json.dumps(
        data, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).replace("<", r"\u003c")
    content = base.replace("%%PAYLOAD%%", payload).encode()
    with dest.open("xb") as out:
        out.write(content)
    return {
        "scope": data["scope"],
        "count": len(data["items"]),
        "sha256": sha(content),
        "independent_acceptance": False,
    }


def main(argv=None):
    cmd = argparse.ArgumentParser(description=__doc__)
    actions = cmd.add_subparsers(dest="action", required=True)
    new = actions.add_parser("pack")
    new.add_argument("--out", type=Path, required=True)
    new.add_argument("--lesson", type=Path)
    new.add_argument("--probes", type=Path)
    actions.add_parser("inspect").add_argument("input", type=Path)
    args = cmd.parse_args(argv)
    try:
        if args.action == "pack":
            result = build(args.out, args.lesson, args.probes)
        else:
            require(
                not args.input.is_symlink()
                and args.input.is_file()
                and args.input.stat().st_size <= LIMIT,
                "请提供小于 8 MiB 的复核记录",
            )
            result = check_submission(parse(args.input.read_bytes(), LIMIT))
    except (
        KeyError,
        AttributeError,
        TypeError,
        RecursionError,
        ValueError,
        OSError,
    ) as exc:
        print(
            str(exc)
            if type(exc) is ValueError
            else "输入、输出路径或记录有误，不覆盖原件",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
