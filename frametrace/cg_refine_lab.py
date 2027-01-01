"""Dry-sieve uncertainty and observed work loops for instrumented drop tests.

Input tolerances are operator-supplied absolute bounds, not confidence intervals.
The blank-corrected loop is not an isolated fracture energy or a DEM threshold.
"""

import csv
import io
import json
import math
import statistics
from itertools import pairwise

from .cg_field import Source, code, digest, fields, number, require
from .cg_field_samples import _same, _unique, drop, percentile, reduction, sieve

TRACE = ("run", "sample", "device", "kind", "t_s", "travel_mm", "force_n")
KINDS = {"sieve_csv", "drop_record", "impact_trace", "blank_trace"}


def inventory(folder, records):
    """Only consume small, explicitly pinned files below the manifest directory."""
    require(type(records) is list and 1 <= len(records) <= 512, "需要原件索引")
    folder = folder.resolve(strict=True)
    seen = set()
    out = {}
    for row in records:
        fields(row, "id", "file", "kind", "sha256")
        uid = code(row["id"])
        name = code(row["file"])
        h = row["sha256"]
        require(
            row["kind"] in KINDS
            and uid not in out
            and type(h) is str
            and h not in seen,
            "重复或类别未知的原件",
        )
        path = folder / name
        require(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= 4 * 1024**2,
            "需提供同目录下的普通文件",
        )
        out[uid] = Source(uid, row["kind"], path, h).check()
        seen.add(h)
    return out


def size_band(curve, tolerance_g):
    eps = number(tolerance_g, 0, 1e6)
    levels = curve["points"]
    w = [float(p["retained_g"]) for p in levels]
    lo = [max(0, m - eps) for m in w]
    hi = [m + eps for m in w]
    require(math.fsum(lo) > 0, "误差覆盖了全部回收质量")
    lower = []
    upper = []
    bands = []
    for i, p in enumerate(levels[:-1], 1):
        fine_lo = math.fsum(lo[i:])
        fine_hi = math.fsum(hi[i:])
        a = 100 * fine_lo / (fine_lo + math.fsum(hi[:i]))
        b = 100 * fine_hi / (fine_hi + math.fsum(lo[:i]))
        if not eps:
            a = b = p["passing_pct"]
        require(a - 1e-8 <= p["passing_pct"] <= b + 1e-8, "筛余与累计通过率不一致")
        lower.append({**p, "passing_pct": a})
        upper.append({**p, "passing_pct": b})
        bands.append({"um": float(p["aperture_um"]), "bounds_pct": [a, b]})

    def size(n):
        # Upper cumulative passing reaches a target at a smaller size.
        left = percentile({"points": upper}, n)
        right = percentile({"points": lower}, n)
        low = left.get("range_um", [left["um"]])[0]
        high = right.get("range_um", [right["um"]])[-1]
        return {
            "nominal": percentile(curve, n),
            "bounds_um": [low, high] if low and high else None,
        }

    return {
        "passing": bands,
        "d10": size(10),
        "d50": size(50),
        "d80": size(80),
        "tolerance_g": eps,
    }


def feed_pair(feed, product, tolerance_g):
    result = reduction(feed, product)
    f, p = (size_band(curve, tolerance_g) for curve in (feed, product))
    a = f["d80"]["bounds_um"]
    b = p["d80"]["bounds_um"]
    result["ratio_bounds"] = [a[0] / b[1], a[1] / b[0]] if a and b else None
    result.update(feed_band=f, product_band=p)
    return result


def trace(source, trial, kind, force_error_n, travel_error_mm, max_gap_s):
    """Load/unload loop. Do not integrate discontinuous time segments."""
    require(kind in ("impact", "blank"), "未知曲线")
    source.as_kind(kind + "_trace").check()
    require(source.path.stat().st_size <= 4 * 1024**2, "曲线过大")
    df = number(force_error_n, 0, 1e7)
    dx = number(travel_error_mm, 0, 1e3)
    gap = number(max_gap_s, 1e-12, 60)
    rows = csv.reader(
        io.StringIO(source.path.read_text(encoding="utf-8-sig")), strict=True
    )
    require(tuple(next(rows, ())) == TRACE, "曲线列名或单位错误")
    series = []
    device = None
    for row in rows:
        require(len(row) == 7 and len(series) < 32768, "曲线长度或列数不符")
        run, sample, unit, test, t, x, f = row
        if device is None:
            device = code(unit)
        require(
            [run, sample, unit, test]
            == [trial["run"], trial["sample_ids"][0], device, kind],
            "仪表或样号不符",
        )
        series.append(
            (
                number(float(t), 0, 3600),
                number(float(x), 0, 1e4),
                number(float(f), 0, 1e9),
            )
        )
    require(
        len(series) >= 5 and max(series[0][2], series[-1][2]) <= df,
        "需记录加载前后零载点",
    )
    require(max(row[2] for row in series) > df, "曲线无法分辨载荷")
    positive = negative = error = 0.0
    unloading = False
    for (ta, xa, fa), (tb, xb, fb) in pairwise(series):
        require(0 < tb - ta <= gap * (1 + 1e-12), "时间中断或逆序")
        step = xb - xa
        if step < 0:
            unloading = True
        require(not unloading or step <= 0, "仅支持单次加载卸载")
        mean = (fa + fb) * 0.5
        value = mean * step * 0.001
        positive += max(value, 0.0)
        negative += max(-value, 0.0)
        error += (df * abs(step) + 2 * dx * (abs(mean) + df)) * 0.001
    require(
        positive > 0 and negative > 0 and positive >= negative, "需可辨认的单次回线"
    )
    return {
        "input_j": positive,
        "returned_j": negative,
        "loss_j": positive - negative,
        "tolerance_j": error,
        "device": device,
        "digest": source.sha256,
        "peak_travel_mm": max(row[1] for row in series),
        "duration_s": series[-1][0] - series[0][0],
        "points": len(series),
    }


def drop_loss(curve, record, raw, blank, level, limits):
    """Require matching probe identity, travel and sample before removing blank work."""
    fields(limits, "force_n", "travel_mm", "mass_g", "max_gap_s")
    error = number(limits["mass_g"], 0, 1e6)
    trial = drop(curve, record.check())
    settings = (limits["force_n"], limits["travel_mm"], limits["max_gap_s"])
    active = trace(raw, trial, "impact", *settings)
    tare = trace(blank, trial, "blank", *settings)
    require(
        active["device"] == tare["device"]
        and abs(active["peak_travel_mm"] - tare["peak_travel_mm"])
        <= 2 * limits["travel_mm"] + 1e-9,
        "空载曲线与试验设备或行程不一致",
    )
    require(
        active["input_j"] <= trial["ideal_energy_j"] + active["tolerance_j"] + 1e-8,
        "加载功大于给定理想可用能量，需核对单位和工况",
    )
    net = active["loss_j"] - tare["loss_j"]
    err = active["tolerance_j"] + tare["tolerance_j"]
    weight = float(curve["initial_g"])
    require(net > err and weight > error, "扣除空载后信号与零不可区分")
    span = [
        1000 * (net - err) / (weight + error),
        1000 * (net + err) / (weight - error),
    ]
    size = size_band(curve, error)
    t10 = next(
        p["bounds_pct"]
        for p in size["passing"]
        if p["um"] == trial["initial_size_um"] / 10
    )
    return {
        **trial,
        "level": code(level),
        "digests": trial["digests"] + [raw.sha256, blank.sha256],
        "source_ids": trial["source_ids"] + [raw.id, blank.id],
        "blank": tare,
        "impact": active,
        "corrected_j": net,
        "corrected_j_per_kg": 1000 * net / weight,
        "bounds_j_per_kg": span,
        "t10_bounds_pct": t10,
        "device": active["device"],
        "scope": "blank_corrected_loop_includes_nonfracture_losses",
    }


def _prediction_range(knots, bounds):
    """Exact piecewise-linear range for independent, disjoint knot boxes.

    On each feasible segment, fix endpoint responses. The interpolant is
    monotone in each abscissa until e=x0 or e=x1. Include both ties explicitly
    as they can be interior to the holdout's uncertainty interval.
    """
    lo, hi = bounds
    if lo < knots[0]["energy_range"][1] or hi > knots[-1]["energy_range"][0]:
        # At least one admissible calibration places part of the sample
        # outside its measured energy range. Never clip it into compliance.
        return None
    candidates = []
    for knot in knots:
        x0, x1 = knot["energy_range"]
        if x0 <= hi and lo <= x1:
            candidates.extend(knot["response_range"])
    for a, b in pairwise(knots):
        candidates.extend(
            y0 + (y1 - y0) * (e - x0) / (x1 - x0)
            for x0 in a["energy_range"]
            for x1 in b["energy_range"]
            for e in bounds
            if x0 < e < x1
            for y0 in a["response_range"]
            for y1 in b["response_range"]
        )
    require(candidates, "留样能级未落入任何有效区间")
    return [min(candidates), max(candidates)]


def _check_bounds(row):
    for name, key, limit in (
        ("corrected_j_per_kg", "bounds_j_per_kg", 1e9),
        ("t10_pct", "t10_bounds_pct", 100),
    ):
        bounds = row[key]
        require(
            len(bounds) == 2
            and number(bounds[0], 0, limit)
            <= number(row[name], 0, limit)
            <= number(bounds[1], 0, limit),
            "名义读数不在仪器误差范围内",
        )


def score(training, validation, tolerance_pp):
    """Replicated corrected work readings, independent held-out samples and run IDs."""
    threshold = number(tolerance_pp, 0, 100)
    require(
        6 <= len(training) <= 120 and 1 <= len(validation) <= 32, "需平行样和独立留样"
    )
    _same(
        training + validation,
        ("lot", "protocol", "initial_size_um", "device"),
        allow_runs=True,
    )
    groups = {}
    for row in training:
        _check_bounds(row)
        groups.setdefault(row["level"], []).append(row)
    require(
        len(groups) >= 3 and min(map(len, groups.values())) >= 2,
        "至少三个独立能级，每档至少两份平行样",
    )
    knots = []
    for uid, g in groups.items():
        vals = [r["t10_pct"] for r in g]
        knots.append(
            {
                "id": uid,
                "n": len(g),
                "energy": statistics.fmean(r["corrected_j_per_kg"] for r in g),
                "energy_range": [
                    min(r["bounds_j_per_kg"][0] for r in g),
                    max(r["bounds_j_per_kg"][1] for r in g),
                ],
                "mean_pct": statistics.fmean(vals),
                "sd_pp": statistics.stdev(vals),
                "response_range": [
                    min(r["t10_bounds_pct"][0] for r in g),
                    max(r["t10_bounds_pct"][1] for r in g),
                ],
            }
        )
    knots.sort(key=lambda r: r["energy"])
    require(
        all(
            a["energy_range"][1] < b["energy_range"][0]
            and a["mean_pct"] <= b["mean_pct"]
            for a, b in pairwise(knots)
        ),
        "能级区间交叠或实测均值逆序",
    )
    scored = []
    for row in validation:
        x = row["corrected_j_per_kg"]
        bracket = next(
            ((a, b) for a, b in pairwise(knots) if a["energy"] <= x <= b["energy"]),
            None,
        )
        require(bracket is not None, "不外推未测能级")
        a, b = bracket
        pred = a["mean_pct"] + (b["mean_pct"] - a["mean_pct"]) * (x - a["energy"]) / (
            b["energy"] - a["energy"]
        )
        err = abs(pred - row["t10_pct"])
        _check_bounds(row)
        prediction = _prediction_range(knots, row["bounds_j_per_kg"])
        worst = (
            None
            if prediction is None
            else max(abs(p - q) for p in prediction for q in row["t10_bounds_pct"])
        )
        scored.append(
            {
                "run": row["run"],
                "predicted_pct": pred,
                "predicted_range_pct": prediction,
                "observed_pct": row["t10_pct"],
                "error_pp": err,
                "worst_pp": worst,
            }
        )
    return {
        "knots": knots,
        "checks": scored,
        "threshold_pp": threshold,
        "mean_error_pp": statistics.fmean(v["error_pp"] for v in scored),
        "nominal_match": all(v["error_pp"] <= threshold for v in scored),
        "bounded_match": all(
            v["worst_pp"] is not None and v["worst_pp"] <= threshold for v in scored
        ),
        "bond_threshold": None,
        "scope": "recorded_lot_only",
    }


def evaluate(manifest):
    require(
        not manifest.is_symlink() and manifest.stat().st_size <= 1048576,
        "清单过大或为外部链接",
    )
    original = digest(manifest)
    doc = json.loads(manifest.read_bytes(), object_pairs_hook=_unique)
    fields(
        doc,
        "sources",
        "limits",
        "feed_product",
        "trials",
        "recovery_pct",
        "max_error_pp",
    )
    sources = inventory(manifest.parent, doc["sources"])
    used = set()

    def take(uid):
        require(code(uid) in sources and uid not in used, "缺少来源或原件复用")
        used.add(uid)
        return sources[uid].check()

    def load(uid):
        return sieve(take(uid), doc["recovery_pct"])

    fields(doc["limits"], "mass_g", "travel_mm", "force_n", "max_gap_s")
    result = {
        "schema": "frametrace.cg.refine-lab.1",
        "manifest_sha256": original,
        "limits": doc["limits"],
        "recovery_pct": doc["recovery_pct"],
        "signed_off": False,
        "calibrated": False,
        "simulation_updates": [],
    }
    if doc["feed_product"] is not None:
        pair = doc["feed_product"]
        fields(pair, "feed", "product")
        result["grading"] = feed_pair(
            load(pair["feed"]), load(pair["product"]), doc["limits"]["mass_g"]
        )
    groups = {"train": [], "holdout": []}
    require(type(doc["trials"]) is list, "试验清单错误")
    for trial in doc["trials"]:
        fields(trial, "role", "level", "sieve", "drop", "impact", "blank")
        require(trial["role"] in groups, "留样标记错误")
        groups[trial["role"]].append(
            drop_loss(
                load(trial["sieve"]),
                take(trial["drop"]),
                take(trial["impact"]),
                take(trial["blank"]),
                trial["level"],
                doc["limits"],
            )
        )
    if doc["trials"]:
        result["response"] = score(
            groups["train"], groups["holdout"], doc["max_error_pp"]
        )
        result["trials"] = groups
    require(used == set(sources), "存在未采用的原件或无试验")
    result["sources"] = {k: v.check().sha256 for k, v in sources.items()}
    require(digest(manifest) == original, "清单已发生变化")
    return result
