"""Inspect evaluated Blender scene geometry and camera ray evidence per frame.

Counts refer to tracked particle centres or exterior assembly anchors. A projected
subject lies inside the camera gate. Visibility is a renderer-provided estimate.
Depth samples are positive camera-to-hit distances in metres. Misses must be
omitted, never filled with the far plane. Gap is in simulation metres.
Error is in scene metres. Exterior anchors explicitly carry a null gap.

Hard tolerances apply to this soft-contact demonstration. The relative change
thresholds below are review cues, not a model judgement or a calibration.
"""

from itertools import pairwise
from math import isfinite
from sys import maxsize

_LIMITS = {
    "max_error_m": 1e-5,
    "min_gap_m": -0.007,
    "max_depth_step_fraction": 0.35,
    "max_visibility_step_fraction": 0.4,
    "max_projection_step_fraction": 0.4,
}


def _distance(value):
    if type(value) not in (float, int):
        return False
    try:
        return isfinite(value)
    except OverflowError:
        return False


def _sample(row, n):
    if type(row) is not dict or type(row.get("frame")) is not int or row["frame"] != n:
        raise ValueError(f"第 {n} 帧缺失、重复或未按顺序提交")
    view = row.get("view")
    if type(view) is not str or not view.strip() or not view.isprintable():
        raise ValueError(f"第 {n} 帧镜头名无效")
    counts = [row.get(k) for k in ("visible", "projected", "total")]
    visible, projected, total = counts
    if (
        any(type(x) is not int for x in counts)
        or not 0 <= visible <= projected <= total <= maxsize
        or not total
    ):
        raise ValueError(f"第 {n} 帧主体计数不一致")
    samples = row.get("depth_m")
    if type(samples) not in (list, tuple) or any(
        not _distance(x) or x <= 0 for x in samples
    ):
        raise ValueError(f"第 {n} 帧只接受正的射线命中距离")
    error, gap = row.get("error_m"), row.get("min_gap_m")
    subjects = row.get("subject_set", "particles")
    if subjects not in ("particles", "assembly_anchors") or "min_gap_m" not in row:
        raise ValueError(f"第 {n} 帧缺少间隙或主体类型未知")
    valid_gap = _distance(gap) if subjects == "particles" else gap is None
    if not _distance(error) or error < 0 or not valid_gap:
        raise ValueError(f"第 {n} 帧轨迹误差或最小间隙无效")

    # The midpoint form avoids overflowing on large finite distances.
    middle = None
    if samples:
        ordered = sorted(samples)
        a, b = ordered[(len(samples) - 1) // 2], ordered[len(samples) // 2]
        middle = a + (b - a) / 2
    return {
        "frame": n,
        "view": view,
        "subject_set": subjects,
        "visible": visible,
        "projected": projected,
        "total": total,
        "visible_fraction": visible / total,
        "projected_fraction": projected / total,
        "depth_samples": len(samples),
        "depth_min_m": min(samples, default=None),
        "depth_max_m": max(samples, default=None),
        "depth_median_m": middle,
        "error_m": error,
        "min_gap_m": gap,
    }


def _issues(cur, prev):
    out = []

    def flag(code, actual, limit, level="block"):
        out.append(
            {
                "frame": cur["frame"],
                "view": cur["view"],
                "level": level,
                "code": code,
                "actual": actual,
                "limit": limit,
            }
        )

    if not cur["depth_samples"]:
        flag("no_depth_hits", 0, 1)
    if not cur["projected"]:
        flag("out_of_frame", 0, 1)
    elif not cur["visible"]:
        flag("fully_occluded", 0, 1)
    if cur["error_m"] > _LIMITS["max_error_m"]:
        flag("cache_drift", cur["error_m"], _LIMITS["max_error_m"])
    if cur["min_gap_m"] is not None and cur["min_gap_m"] < _LIMITS["min_gap_m"]:
        flag("excess_overlap", cur["min_gap_m"], _LIMITS["min_gap_m"])

    if prev is None:
        return out
    if cur["subject_set"] != prev["subject_set"]:
        raise ValueError(f"第 {cur['frame']} 帧切换主体类型但缺少切点")
    if cur["view"] != prev["view"]:
        raise ValueError(f"第 {cur['frame']} 帧切换镜头但缺少切点")
    # Different subject sets are not comparable. Report this explicitly rather
    # than treating a changed denominator as evidence of a camera movement.
    if cur["total"] != prev["total"]:
        flag("subject_count_changed", cur["total"], prev["total"])
        return out
    a, b = prev["depth_median_m"], cur["depth_median_m"]
    if a is not None and b is not None:
        step = abs(a - b) / max(a, b)
        if step > _LIMITS["max_depth_step_fraction"]:
            flag("depth_step", step, _LIMITS["max_depth_step_fraction"], "review")
    for key, code in (("visible", "visibility"), ("projected", "projection")):
        step = abs(cur[key] - prev[key]) / cur["total"]
        limit = _LIMITS[f"max_{code}_step_fraction"]
        if step > limit:
            flag(f"{code}_step", step, limit, "review")
    return out


def _summary(rows, issues):
    gated = {i["frame"] for i in issues if i["level"] == "block"}
    review = {i["frame"] for i in issues if i["level"] == "review"}
    worst = max(rows, key=lambda r: r["error_m"])
    measured = [r for r in rows if r["min_gap_m"] is not None]
    closest = min(measured, key=lambda r: r["min_gap_m"], default=None)
    hit = [r for r in rows if r["depth_samples"]]
    return {
        "frames": len(rows),
        "min_visible": min(r["visible"] for r in rows),
        "min_projected": min(r["projected"] for r in rows),
        "min_visible_fraction": min(r["visible_fraction"] for r in rows),
        "min_projected_fraction": min(r["projected_fraction"] for r in rows),
        "depth_samples": sum(r["depth_samples"] for r in hit),
        "depth_frames": len(hit),
        "depth_min_m": min((r["depth_min_m"] for r in hit), default=None),
        "depth_max_m": max((r["depth_max_m"] for r in hit), default=None),
        "max_error_m": worst["error_m"],
        "max_error_frame": worst["frame"],
        "gap_frames": len(measured),
        "min_gap_m": closest["min_gap_m"] if closest else None,
        "min_gap_frame": closest["frame"] if closest else None,
        "blocked_frames": len(gated),
        "review_frames": len(review),
        "issue_frames": len(review | gated),
    }


def check(frame_rows, cuts):
    """Check ordered rows, with 1-based shot starts including the first frame.

    A malformed timeline raises ValueError. Missing or failing evidence returns
    a blocked report. 'passed' covers the measured hard checks only. Warnings
    can coexist with a hard failure on the same frame. Consecutive frames are
    compared within cuts only. No pixel, simulation or model sign-off is implied.
    """
    if type(frame_rows) not in (list, tuple) or not frame_rows:
        raise ValueError("需要非空逐帧证据列表")
    n = len(frame_rows)
    if (
        type(cuts) not in (list, tuple)
        or not cuts
        or cuts[0] != 1
        or any(type(c) is not int or not 1 <= c <= n for c in cuts)
        or any(b <= a for a, b in pairwise(cuts))
    ):
        raise ValueError("切点须为从 1 起严格递增的镜头首帧")
    samples, shots, issues = [], [], []
    starts = list(cuts)
    for first, stop in zip(starts, starts[1:] + [n + 1], strict=True):
        rows, findings = [], []
        for frame in range(first, stop):
            row = _sample(frame_rows[frame - 1], frame)
            findings.extend(_issues(row, rows[-1] if rows else None))
            rows.append(row)
        shots.append(
            {
                "start": first,
                "end": stop - 1,
                "view": rows[0]["view"],
                "subject_set": rows[0]["subject_set"],
                **_summary(rows, findings),
            }
        )
        issues.extend(findings)
        samples.extend(rows)
    summary = _summary(samples, issues) | {"shots": len(shots)}
    blocked = summary["blocked_frames"] != 0
    return {
        "schema": "frametrace.fusion-qc.v1",
        "scope": "scene_geometry_and_camera_rays_only",
        "passed": not blocked,
        "status": "blocked" if blocked else "inspect" if issues else "clear",
        "human_review": True,
        "signed_off": False,
        "model_calls": 0,
        "cuts": starts,
        "limits": dict(_LIMITS),
        "summary": summary,
        "shots": shots,
        "issues": issues,
        "samples": samples,
    }
