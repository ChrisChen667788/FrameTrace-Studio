"""Read-only recheck of the isolated script ledger, SQLite snapshots and files."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

from starlette.responses import JSONResponse

from frametrace.workbench import unpack

from .workshop_probe import MARKER, check, checked_file, digest, save

# These are evidence limits. Do not turn them into supplier or user test results.
SPECIAL = {
    "local_reports": "n017 n018",
    "local_cut": "n019",
    "synthetic_control": "n004 n089 n092 n098 n100 v519",
    "mock_order_or_provider": "v502 v503 v504 v505 v506 n081 n082 n083 n084 n085 n086 n087 n088 x501 x502 x503 x506",
    "synthetic_identity_or_vote": "v116 v117 v118 v500 v501 v513 v514 v516 n023 n032 n044 n067 n077 n078 n079 n080 n091 n097 n099 x202 x213 x504 x505",
    "offline_only": "v509 n075 n076 x209 x214 x511 x601",
}


def evidence(item):
    key = item["id"]
    for name, items in SPECIAL.items():
        if key in items.split() and (
            not name.startswith("local") or item["material"].startswith("local")
        ):
            return name
    return "synthetic"


def domain(key, d):
    if key == "v412":
        return (
            d["equal"]
            and d["audio_equal"]
            and d["subtitle_equal"]
            and len(d["reused"]) == 3
            and d["rebuilt"] == ["S01"]
        )
    if key == "n046":
        return any(
            c["locked"] and c["id"] == d["ops"][0]["id"] for c in d["document"]["cuts"]
        )
    if key == "n018":
        return d["applied"] and bool(d["mapping"])
    if key == "n019":
        return d["duration"] == 4 and len(d["notes"]) == 1
    if key == "n065":
        return not d["issues"] and d["frames"] > 0
    if key in {"n087", "x503"}:
        return d["changed"] == d["frames"] - 2 and d["locked"] > 0
    if key == "n089":
        return d["p95"] == 220 and not d["threshold_met"]
    if key == "x208":
        return d["passed"] and d["max_mm"] <= d["tolerance"]
    if key == "x209":
        return d["failed"] == 0 and d["total"] > 0
    if key == "v519":
        return len(d["issues"]) == 1 and d["issues"][0].endswith(" · delivery.zip")
    rules = {
        "v200": {"eligible": True},
        "v202": {"match": True},
        "n032": {"approved": True},
        "n004": {"passed": False},
        "n086": {"engineering": False},
        "n093": {"writes": 1},
        "n092": {"passed": False},
        "n098": {"passed": False},
        "n100": {"public": False, "passed": False, "gate": "延后"},
        "x204": {"manufacturing_approved": False},
        "x214": {"sample": True, "manufacturing_approved": False, "within": True},
        "x506": {"posted": False, "count": 1},
        "x511": {"physical_machines_verified": False},
        "x601": {"public": False, "count": 0},
    }
    if key in rules:
        return all(d[k] == v for k, v in rules[key].items())
    return None


def select_entries(ledger, only):
    """Restrict work without shortening the original ledger or hiding duplicates."""
    entries = ledger["tools"]
    index = {entry["id"]: entry for entry in entries}
    check(
        len(entries) == len(index) == ledger["total"],
        "原始目录存在重复编号或数量不符",
    )
    check(only and len(only) == len(set(only)), "专项编号为空或重复")
    check(set(only) <= index.keys(), "专项编号不在本次目录中")
    return [index[key] for key in only]


def check_outputs(entry, current):
    """Literal hints can describe alternatives. Check delegated and fileless contracts."""
    names = [f["name"] for f in entry["files"]]
    check(len(names) == len(set(names)), "重复文件名")
    hints = current["output_hints"]
    if current["output_writer"]:
        check(
            bool(hints) and sorted(names) == sorted(hints), "委托写出的文件与目录不符"
        )
    if current["result_hint"] and not hints:
        check(not names, "标注为无文件的结果实际写出了文件")
    return {
        "observed": sorted(names),
        "described": hints,
        "writer": current["output_writer"],
        "result_hint": current["result_hint"],
    }


def audit(out, *, only=None):
    check(
        (out / ".workshop").read_text() == MARKER and not (out / "local").is_symlink(),
        "只审计演练目录",
    )
    root = (out / "local").resolve()
    ledger = json.loads((out / "workshop.json").read_text())
    entries = ledger["tools"] if only is None else select_entries(ledger, only)
    if only is not None:
        from frametrace.library_next import catalog

        current = catalog()
        descriptors = {item["id"]: item for item in current["items"]}
        check(set(only) <= descriptors.keys(), "未安装所选工具")
        check(ledger["version"] == current["build"], "当前构建和演练记录版本不一致")
    with closing(
        sqlite3.connect((root / "workspace.sqlite").as_uri() + "?mode=ro", uri=True)
    ) as db:
        db.row_factory = sqlite3.Row
        check(db.execute("pragma quick_check").fetchone()[0] == "ok", "演练数据库损坏")
        rows = [unpack(r) for r in db.execute("select * from studio_run")]
    indexed = {digest(JSONResponse(row).body): row for row in rows}
    snapshots = {
        e["id"]: indexed[e["result_sha256"]]
        for e in ledger["tools"]
        if e.get("result_sha256") in indexed
        and e.get("state") == "verified"
        and e.get("http") == 200
        and indexed[e["result_sha256"]]["op"] == e["id"]
        and indexed[e["result_sha256"]]["version"] == ledger["version"]
    }

    def prior(key):
        return snapshots[key]["result"].get("data", {})

    checks = []
    for entry in entries:
        op = entry["id"]
        stage = "运行回读"
        result = {
            "id": op,
            "title": entry.get("title", op),
            "status": "failed",
            "evidence": evidence(entry) if "material" in entry else "none",
        }
        try:
            check(entry["state"] == "verified" and entry["http"] == 200, "缺少成功运行")
            row = indexed[entry["result_sha256"]]
            check(
                row["op"] == op and row["version"] == ledger["version"],
                "版本或工具不匹配",
            )
            stage = "文件核验"
            check(len(row["files"]) == len(entry["files"]), "文件清单不一致")
            for f, receipt in zip(row["files"], entry["files"]):
                check(f == {k: receipt[k] for k in f}, "摘要清单变化")
                p = root / row["pid"] / "studio" / row["rid"] / f["name"]
                check(
                    not p.is_symlink() and p.resolve().is_relative_to(root), "路径异常"
                )
                check(
                    checked_file(f, p.read_bytes()) == receipt["check"], "文件复核不符"
                )
            stage = "业务规则"
            accepted = domain(op, row["result"].get("data", {}))
            if accepted is None:
                from .workshop_rules import engineering

                accepted = engineering(
                    op,
                    prior(op),
                    row["result"].get("rows", []),
                    row["inputs"],
                    root / row["pid"] / "studio" / row["rid"],
                    prior,
                )
            check(accepted is True, "业务规则缺失或条件不符")
            if only is not None:
                stage = "目录说明"
                check(entry["summary"] == row["result"]["summary"][:160], "摘要不一致")
                result["outputs"] = check_outputs(entry, descriptors[op])
            result.update(
                status="consistent",
                sequence=row["seq"],
                utc=row["saved"],
                summary=entry["summary"],
                files=len(entry["files"]),
                rule=accepted,
            )
        except (
            KeyError,
            ValueError,
            TypeError,
            IndexError,
            OSError,
            StopIteration,
            ArithmeticError,
            RuntimeError,
        ) as e:
            result["error"] = type(e).__name__
            if only is not None:
                result["stage"] = stage
                if isinstance(e, KeyError) and e.args and e.args[0] in descriptors:
                    result["missing_record"] = e.args[0]
        checks.append(result)
    counts = Counter(c["status"] for c in checks)
    passed = len(checks) == len({i["id"] for i in checks}) == ledger["total"] == counts[
        "consistent"
    ] and bool(checks)
    report = {
        "passed": passed,
        "scope": "隔离执行摘要与磁盘复核。每个目录项必须满足至少一条样例规则。非独立人员验收。",
        "counts": counts,
        "files": sum(c.get("files", 0) for c in checks),
        "rules": sum(c.get("rule") is True for c in checks),
        "evidence": Counter(c["evidence"] for c in checks),
        "records": checks,
    }
    if only is not None:
        report.update(
            passed=False,
            selection_consistent=counts["consistent"] == len(only),
            independent_acceptance=False,
            selected=len(only),
            catalog_total=ledger["total"],
            catalog_revision=current["revision"],
            scope="仅核查所选样例、业务规则与产物。未选项不计入本次结果，不作全量或独立验收。",
        )
        save(out / "audit-selection.json", report)
    else:
        save(out / "audit.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--only", nargs="+", help="专项演练的完整工具编号，不支持前缀")
    args = parser.parse_args()
    try:
        report = audit(args.out, only=args.only)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc) if type(exc) is ValueError else "演练目录或记录不完整")
    print({k: v for k, v in report.items() if k != "records"})
    if not report.get("selection_consistent", report["passed"]):
        print([c["id"] for c in report["records"] if c["status"] == "failed"])
        raise SystemExit(1)
