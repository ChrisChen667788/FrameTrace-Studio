"""Run or replay the private, strictly local field-calibration evidence graph."""

import argparse
import csv
import hashlib
import json
import subprocess
from pathlib import Path

from pypdf.errors import PdfReadError

from frametrace import cg_field as field
from frametrace import cg_field_motion as motion
from frametrace import cg_field_samples as lab
from frametrace.storage_profile import storage_root, use_temp

SCHEMA = "frametrace.cg-field.v1"


def unique(items):
    values = dict(items)
    field.require(len(values) == len(items), "清单字段重复")
    return values


def _json(path):
    field.require(
        not path.is_symlink() and path.is_file() and path.stat().st_size <= 1048576,
        "清单须为 1 MiB 以内普通文件",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def _check(op, args, src, prior):
    a = args

    def sample(key):
        return prior(key, "sieve", "pool")

    match op:
        case "anchor":
            field.fields(a, "source", "page", "quote")
            return field.pdf_anchor(src(a["source"]), a["page"], a["quote"])
        case "mill_spec":
            field.fields(a, "source", "table", "process", "grading")
            return field.mill_spec(
                src(a["source"]), a["table"], a["process"], a["grading"]
            )
        case "measure":
            field.fields(a, "source", "feature", "scale")
            s = a["scale"]
            if s is not None:
                s = s | {"record": src(s["record"])}
            return field.measure(src(a["source"]), a["feature"], scale=s)
        case "reconcile":
            field.fields(a, "views", "survey", "mm", "uncertainty_mm")
            return field.reconcile(
                [prior(k, "measure") for k in a["views"]],
                src(a["survey"]),
                a["mm"],
                a["uncertainty_mm"],
            )
        case "plate_region":
            field.fields(a, "source", "region")
            return field.plate_region(src(a["source"]), a["region"])
        case "plate":
            field.fields(a, "source", "spec", "region", "readings")
            return field.plate_comparison(
                src(a["source"]),
                prior(a["spec"], "mill_spec"),
                region=a["region"],
                readings=a["readings"],
            )
        case "cadence":
            field.fields(a, "source", "box", "offsets", "dark_below")
            return motion.cadence(
                motion.track(src(a["source"]), a["box"], a["offsets"], a["dark_below"])
            )
        case "rpm":
            field.fields(a, "cadence", "proof")
            proof = dict(a["proof"])
            for k in ("clock", "geometry", "meter"):
                proof[k] = src(proof[k])
            return motion.rpm_check(prior(a["cadence"], "cadence"), proof)
        case "sieve":
            field.fields(a, "source", "recovery_tolerance_pct")
            curve = lab.sieve(src(a["source"]), a["recovery_tolerance_pct"])
        case "pool":
            field.fields(a, "samples")
            curve = lab.pool([sample(k) for k in a["samples"]])
        case "compare_grading":
            field.fields(a, "sample", "spec")
            measured = sample(a["sample"])
            field.require(
                measured["stage"] == "overflow", "设计细度只与闭路产品取样比较"
            )
            spec = prior(a["spec"], "mill_spec")
            info = lab.passing(measured, spec["sieve_um"])
            delta = (
                None
                if info["passing_pct"] is None
                else info["passing_pct"] - spec["passing_percent"]
            )
            return info | {
                "delta_vs_design_pp": delta,
                "scope": "grading_comparison_only",
            }
        case "reduction":
            field.fields(a, "feed", "product")
            return lab.reduction(sample(a["feed"]), sample(a["product"]))
        case "impact":
            field.fields(a, "sample", "source")
            return lab.drop(prior(a["sample"], "sieve"), src(a["source"]))
        case "holdout":
            field.fields(a, "training", "validation", "max_error_pp")
            return lab.holdout(
                [prior(k, "impact") for k in a["training"]],
                [prior(k, "impact") for k in a["validation"]],
                a["max_error_pp"],
            )
        case _:
            raise ValueError("未知证据检查项")
    curve["percentiles"] = {str(p): lab.percentile(curve, p) for p in (10, 50, 80)}
    return curve


def evaluate(manifest):
    checksum = field.digest(manifest)
    spec = _json(manifest)
    field.fields(spec, "schema", "case", "sources", "checks")
    field.require(
        spec["schema"] == SCHEMA
        and type(spec["checks"]) is list
        and 1 <= len(spec["checks"]) <= 256,
        "清单版本或检查数不符",
    )
    case = field.code(spec["case"])
    files = field.sources(manifest.parent, spec["sources"])
    results = {}
    used = set()

    def src(name):
        field.require(field.code(name) in files, "未知来源")
        used.add(name)
        return files[name]

    def prior(name, *ops):
        field.require(
            field.code(name) in results and results[name]["op"] in ops,
            "前置检查不存在或证据类别不符",
        )
        return results[name]["result"]

    for step in spec["checks"]:
        field.fields(step, "id", "op", "args")
        key = field.code(step["id"])
        field.require(key not in results and key not in files, "检查编号冲突")
        result = _check(field.code(step["op"]), step["args"], src, prior)
        results[key] = {"op": step["op"], "args": step["args"], "result": result}
    field.require(used == set(files), "存在未使用的原件")
    field.require(field.digest(manifest) == checksum, "执行中清单变化")
    evidence = [
        {"id": s.id, "kind": s.kind, "sha256": s.check().sha256} for s in files.values()
    ]
    required = {
        "reconcile": "survey_comparison",
        "plate": "legible_nameplate",
        "rpm": "witnessed_speed",
        "compare_grading": "overflow_sieve",
        "reduction": "paired_sieve",
        "holdout": "impact_holdout",
    }
    pending = []
    for op, name in required.items():
        found = [v["result"] for v in results.values() if v["op"] == op]
        if not found or not all(_supported(op, row) for row in found):
            pending.append(name)
    return {
        "schema": SCHEMA,
        "case": case,
        "manifest_sha256": checksum,
        "sources": evidence,
        "checks": results,
        "pending": pending,
        "independent_acceptance": False,
        "simulation_updates": [],
    }


def _supported(op, row):
    if op == "reconcile":
        return row["consistent"]
    if op == "plate":
        return row["delta_kw"] == 0
    if op == "compare_grading":
        return row["method"] == "sieve"
    if op == "reduction":
        return row["reduction_ratio"] is not None
    return row["within_limit"]


def encode(report):
    return (
        json.dumps(
            report, ensure_ascii=False, allow_nan=False, sort_keys=True, indent=2
        ).encode("utf-8")
        + b"\n"
    )


def run(manifest, output, *, verify=False):
    if verify:
        field.require(
            not output.is_symlink() and output.is_file(), "复验需提供普通文件"
        )
    else:
        field.require(
            not output.exists() and not output.is_symlink(), "不能覆盖已有证据"
        )
    raw = encode(evaluate(manifest))
    if verify:
        field.require(
            output.stat().st_size == len(raw) and output.read_bytes() == raw,
            "证据复演不一致",
        )
    else:
        with output.open("xb") as f:
            f.write(raw)
    return hashlib.sha256(raw).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["run", "verify"])
    p.add_argument("manifest", type=Path)
    p.add_argument("report", type=Path)
    a = p.parse_args()
    try:
        root = storage_root()
        if root:
            use_temp(root)
            field.require(
                a.report.parent.resolve(strict=True).is_relative_to(root),
                "结果应在项目盘已有目录内",
            )
        print(run(a.manifest, a.report, verify=a.action == "verify"))
    except (
        OSError,
        KeyError,
        AttributeError,
        ArithmeticError,
        csv.Error,
        ValueError,
        TypeError,
        RecursionError,
        subprocess.SubprocessError,
        PdfReadError,
    ) as exc:
        p.exit(2, f"现场证据核对未完成，检查清单与原件 · {type(exc).__name__}\n")


if __name__ == "__main__":
    main()
