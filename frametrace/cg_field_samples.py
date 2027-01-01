"""Dry sieve and impact-response evidence, independent of the demonstration solver.

Passing is a percentage of recovered dry mass. A response model describes
a recorded test series only. It cannot set a simulation bond threshold.
"""

import csv
import io
import itertools
import json
import math
import re
from datetime import datetime
from decimal import Context, Decimal, localcontext
from statistics import fmean, stdev

from .cg_field import code, fields, number, require

COLUMNS = (
    "lot",
    "run",
    "sample",
    "stage",
    "window",
    "method",
    "initial_g",
    "aperture_um",
    "retained_g",
)
_PRECISION = Context(prec=42)


def _dec(cell, allow_zero=False):
    require(
        isinstance(cell, str)
        and bool(re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.[0-9]{1,6})?", cell)),
        "质量与筛孔须为十进制正数",
    )
    result = Decimal(cell)
    require(result > 0 or allow_zero, "筛样质量不得为零")
    return result


def _txt(value):
    return format(value.normalize(), "f")


def sieve(src, recovery_tolerance_pct):
    """One certified sample per CSV. Zero aperture is the required pan."""
    src.as_kind("sieve_csv")
    require(src.path.stat().st_size <= 131072, "筛析文件过大")
    reader = csv.reader(
        io.StringIO(src.path.read_text(encoding="utf-8-sig")), strict=True
    )
    require(tuple(next(reader, ())) == COLUMNS, "筛析列名或顺序有误")
    rows = list(reader)
    require(
        2 <= len(rows) <= 128 and all(len(row) == len(COLUMNS) for row in rows),
        "筛析须有筛层和底盘",
    )
    title = rows[0][:-2]
    require(
        all(row[:-2] == title for row in rows),
        "混入异批、异样、异时、异方法或不同总质量",
    )
    lot, run, sample, stage, window, method, initial = title
    for key in (lot, run, sample):
        code(key)
    require(
        stage in ("feed", "product", "drop", "overflow", "underflow")
        and method == "dry_sieve",
        "需提供干筛试样及明确的取样点",
    )
    start, end = (datetime.fromisoformat(t) for t in window.split("/"))
    require(start.tzinfo and end.tzinfo and end > start, "需要带时区的有效取样时间窗")
    with localcontext(_PRECISION):
        weight = _dec(initial)
        levels = [(_dec(row[-2], True), _dec(row[-1], True)) for row in rows]
        require(
            levels[-1][0] == 0
            and all(a[0] > b[0] for a, b in itertools.pairwise(levels)),
            "筛孔应唯一、降序、底盘为 0",
        )
        total = sum(row[1] for row in levels)
        tol = Decimal(str(number(recovery_tolerance_pct, 0, 5)))
        require(
            total > 0 and abs(total - weight) * 100 <= tol * weight,
            "干质量回收超出声明限差",
        )
        return _curve(
            {
                "lot": lot,
                "run": run,
                "sample_ids": [sample],
                "source_ids": [src.id],
                "digests": [src.sha256],
                "stage": stage,
                "window": window,
                "method": method,
            },
            levels,
            weight,
        )


def _curve(metadata, levels, weight):
    recovered = sum(m for _, m in levels)
    remaining = recovered
    records = []
    for aperture, mass in levels:
        remaining -= mass
        records.append(
            {
                "aperture_um": _txt(aperture),
                "retained_g": _txt(mass),
                "passing_pct": float(100 * remaining / recovered) if aperture else None,
            }
        )
    return {
        **metadata,
        "initial_g": _txt(weight),
        "recovered_g": _txt(recovered),
        "recovery_pct": float(recovered * 100 / weight),
        "points": records,
    }


def _points(curve):
    return [
        (float(p["aperture_um"]), p["passing_pct"])
        for p in reversed(curve["points"])
        if p["passing_pct"] is not None
    ]


def passing(curve, um):
    """Use a measured sieve or an in-range log-aperture interpolation."""
    x = number(um, 1e-6)
    points = _points(curve)
    for size, pct in points:
        if size == x:
            return {"aperture_um": x, "passing_pct": pct, "method": "sieve"}
    for (a, pa), (b, pb) in itertools.pairwise(points):
        if a < x < b:
            return {
                "aperture_um": x,
                "passing_pct": pa + (pb - pa) * math.log(x / a) / math.log(b / a),
                "method": "log_interpolation",
            }
    return {"aperture_um": x, "passing_pct": None, "method": "outside_bracket"}


def percentile(curve, percent):
    p = number(percent, 0, 100)
    pts = _points(curve)
    hits = [s for s, q in pts if p == q]
    if len(hits) > 1:
        return {"um": None, "method": "plateau", "range_um": [min(hits), max(hits)]}
    if hits:
        return {"um": hits[0], "method": "sieve"}
    for (a, pa), (b, pb) in itertools.pairwise(pts):
        if pa < p < pb:
            return {
                "um": a * math.exp(math.log(b / a) * (p - pa) / (pb - pa)),
                "method": "log_interpolation",
            }
    return {"um": None, "method": "outside_bracket"}


def _same(series, keys, allow_runs=False):
    ids = set()
    digests = set()
    for s in series:
        require(
            all(series[0][k] == s[k] for k in keys),
            "来源边界不匹配，禁止跨批次、时间或方法配对",
        )
        require(
            not digests.intersection(s["digests"])
            and not ids.intersection(s["sample_ids"]),
            "重复样号或原件，不能充当独立数据",
        )
        digests.update(s["digests"])
        ids.update(s["sample_ids"])
    if allow_runs:
        require(len({s["run"] for s in series}) == len(series), "重复试验编号")


def pool(series):
    """Mass-weighted split-sample recombination, never a mean of percentages."""
    require(2 <= len(series) <= 32, "需至少两份独立分样")
    _same(series, ("lot", "run", "window", "method", "stage"))
    with localcontext(_PRECISION):
        mesh = [p["aperture_um"] for p in series[0]["points"]]
        require(
            all([p["aperture_um"] for p in s["points"]] == mesh for s in series),
            "分样使用不同筛组",
        )
        weights = [
            (Decimal(ap), sum(Decimal(s["points"][i]["retained_g"]) for s in series))
            for i, ap in enumerate(mesh)
        ]
        meta = {
            key: series[0][key] for key in ("lot", "run", "window", "method", "stage")
        }
        for key in ("sample_ids", "source_ids", "digests"):
            meta[key] = [x for s in series for x in s[key]]
        return _curve(meta, weights, sum(Decimal(s["initial_g"]) for s in series))


def reduction(feed, product):
    _same([feed, product], ("lot", "run", "window", "method"))
    require(
        feed["stage"] == "feed" and product["stage"] == "product",
        "需要同工况的给料及破碎产品",
    )
    f = percentile(feed, 80)
    p = percentile(product, 80)
    apertures = sorted({s for s, _ in _points(feed)} & {s for s, _ in _points(product)})
    return {
        "f80": f,
        "p80": p,
        "reduction_ratio": f["um"] / p["um"] if f["um"] and p["um"] else None,
        "delta_passing_pp": [
            {
                "aperture_um": s,
                "delta_pp": passing(product, s)["passing_pct"]
                - passing(feed, s)["passing_pct"],
            }
            for s in apertures
        ],
    }


def _unique(entries):
    data = dict(entries)
    require(len(data) == len(entries), "多次记录同一字段")
    return data


def drop(curve, src):
    """Single drop, ideal potential energy only. Use a measured d/10 sieve."""
    src.as_kind("drop_record")
    require(src.path.stat().st_size <= 16384, "试验单过大")
    test = json.loads(src.path.read_bytes(), object_pairs_hook=_unique)
    fields(
        test,
        "lot",
        "run",
        "sample",
        "window",
        "protocol",
        "top_size_um",
        "hammer_kg",
        "height_m",
        "dry_mass_g",
        "drops",
    )
    require(
        curve["stage"] == "drop"
        and curve["sample_ids"] == [test["sample"]]
        and all(test[k] == curve[k] for k in ("lot", "run", "window")),
        "落锤单与筛样不匹配",
    )
    require(
        type(test["drops"]) is int
        and test["drops"] == 1
        and Decimal(curve["initial_g"]) == _dec(test["dry_mass_g"]),
        "仅支持质量一致的单次落锤记录",
    )
    code(test["protocol"])
    top = number(test["top_size_um"], 0.001, 1e7)
    t10 = passing(curve, top / 10)
    require(t10["method"] == "sieve", "缺少对应初始粒径十分之一的实测筛孔")
    energy = (
        number(test["hammer_kg"], 0.001, 1e6)
        * 9.80665
        * number(test["height_m"], 0.0001, 100)
    )
    return {
        "lot": curve["lot"],
        "protocol": test["protocol"],
        "run": curve["run"],
        "window": curve["window"],
        "sample_ids": curve["sample_ids"],
        "digests": curve["digests"] + [src.sha256],
        "source_ids": curve["source_ids"] + [src.id],
        "initial_size_um": top,
        "ideal_energy_j": energy,
        "specific_j_per_kg": energy * 1000 / float(curve["initial_g"]),
        "t10_pct": t10["passing_pct"],
        "scope": "ideal_drop_not_bond_strength",
    }


def response(tests):
    """Interpolate replicated mean measurements only within their observed range."""
    require(6 <= len(tests) <= 128, "至少三个能级，每级至少两份平行样")
    _same(tests, ("lot", "protocol", "initial_size_um"), allow_runs=True)
    groups = {}
    for row in tests:
        groups.setdefault(row["specific_j_per_kg"], []).append(row["t10_pct"])
    require(
        len(groups) >= 3 and all(len(v) >= 2 for v in groups.values()),
        "能级或平行试验不足",
    )
    knots = [
        {"specific_j_per_kg": e, "mean_t10": fmean(v), "sd_pp": stdev(v), "n": len(v)}
        for e, v in sorted(groups.items())
    ]
    require(
        all(a["mean_t10"] <= b["mean_t10"] for a, b in itertools.pairwise(knots)),
        "实测能级均值倒置，不能自动拟合",
    )
    return knots


def holdout(training, validation, max_error_pp):
    require(1 <= len(validation) <= 32, "必须保留独立样本")
    _same(
        training + validation, ("lot", "protocol", "initial_size_um"), allow_runs=True
    )
    knots = response(training)
    limit = number(max_error_pp, 0, 100)
    scored = []
    for trial in validation:
        x = trial["specific_j_per_kg"]
        require(
            knots[0]["specific_j_per_kg"] <= x <= knots[-1]["specific_j_per_kg"],
            "验证能量超出已测范围，拒绝外推",
        )
        for lo, hi in itertools.pairwise(knots):
            if x <= hi["specific_j_per_kg"]:
                f = (x - lo["specific_j_per_kg"]) / (
                    hi["specific_j_per_kg"] - lo["specific_j_per_kg"]
                )
                pred = lo["mean_t10"] + f * (hi["mean_t10"] - lo["mean_t10"])
                scored.append(
                    {
                        "run": trial["run"],
                        "predicted_pct": pred,
                        "observed_pct": trial["t10_pct"],
                        "absolute_pp": abs(pred - trial["t10_pct"]),
                    }
                )
                break
    errors = [r["absolute_pp"] for r in scored]
    return {
        "knots": knots,
        "validation": scored,
        "mae_pp": fmean(errors),
        "max_error_pp": max(errors),
        "within_limit": max(errors) <= limit,
        "scope": "within_lot_only",
        "bond_threshold": None,
    }
