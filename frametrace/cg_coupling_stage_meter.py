"""Offline bench instrumentation: no automatic modification of simulation controls."""

import csv
import hashlib
import io
from itertools import pairwise
from math import fsum, isfinite, pi, sqrt

from .cg_field import code, require

HEADER = (
    "sample",
    "t_s",
    "rpm",
    "shaft_nm",
    "empty_nm",
    "rpm_err",
    "shaft_err_nm",
    "empty_err_nm",
)


def parse_meter(data):
    require(0 < len(data) <= 4 * 1024**2, "Meter file size")
    rows = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
    require(tuple(next(rows, ())) == HEADER, "Bad meter units")
    ids = set()
    trace = []
    for row in rows:
        require(len(row) == len(HEADER), "Missing field")
        code(row[0])
        require(row[0] not in ids, "Duplicate observation")
        ids.add(row[0])
        t, rpm, shaft, empty, drpm, dshaft, dempty = map(float, row[1:])
        require(
            all(
                isfinite(n) and abs(n) < 1e12
                for n in (t, rpm, shaft, empty, drpm, dshaft, dempty)
            )
            and min(drpm, dshaft, dempty) >= 0,
            "Invalid measurement",
        )
        require(t >= 0 and (not trace or t > trace[-1][0]), "Non-increasing time")
        trace.append((t, rpm * pi / 30, shaft - empty, drpm * pi / 30, dshaft + dempty))
    require(len(trace) >= 3, "Sparse trace")
    return trace


def clip_trace(trace, lo, hi, max_gap):
    require(trace[0][0] <= lo < hi <= trace[-1][0], "Outside meter coverage")
    inside = []
    for a, b in pairwise(trace):
        if b[0] <= lo or a[0] >= hi:
            continue
        require(b[0] - a[0] <= max_gap + 1e-12, "Meter dropout")
        for t in (max(lo, a[0]), min(hi, b[0])):
            if inside and t == inside[-1][0]:
                continue
            f = (t - a[0]) / (b[0] - a[0])
            inside.append(
                (t, *(x + (y - x) * f for x, y in zip(a[1:], b[1:], strict=True)))
            )
    return inside


def work_parts(a, b):
    """Integral of linear speed times linear torque. Split at either zero."""
    t, x, y, dx, dy = a
    s, u, v, du, dv = b
    breaks = [0.0, 1.0]
    for left, right in ((x, u), (y, v)):
        if left * right < 0:
            breaks.append(left / (left - right))
    pos = neg = 0.0
    for p, q in pairwise(sorted(breaks)):

        def power(h):
            return (x + (u - x) * h) * (y + (v - y) * h)

        area = (s - t) * (q - p) * (power(p) + 4 * power((p + q) / 2) + power(q)) / 6
        pos += max(0, area)
        neg += min(0, area)
    er = max(dx, du)
    et = max(dy, dv)
    bound = (s - t) * (max(abs(x), abs(u)) * et + max(abs(y), abs(v)) * er + er * et)
    return pos, neg, bound


def meter_report(data, lo, hi, omega, wall):
    if data is None:
        return {"status": "missing_meter", "applied": False}
    trace = clip_trace(parse_meter(data), lo, hi, 1 / 24)
    pieces = [work_parts(a, b) for a, b in pairwise(trace)]
    drive, brake, error = (fsum(values) for values in zip(*pieces, strict=True))
    offset = fsum(
        (b[0] - a[0]) * ((b[1] + a[1]) / 2 - omega) for a, b in pairwise(trace)
    )
    rms = sqrt(
        fsum(
            (b[0] - a[0])
            * (
                (a[1] - omega) ** 2
                + (a[1] - omega) * (b[1] - omega)
                + (b[1] - omega) ** 2
            )
            / 3
            for a, b in pairwise(trace)
        )
        / (hi - lo)
    )
    return {
        "status": "screened_only",
        "sha256": hashlib.sha256(data).hexdigest(),
        "applied": False,
        "omega_rms_rad_s": rms,
        "phase_error_rad": offset,
        "within_speed_band": all(abs(r[1] - omega) <= r[3] + 1e-12 for r in trace),
        "driving_j": drive,
        "braking_j": brake,
        "error_bound_j": error,
        "net_j": drive + brake,
        "unattributed_j": drive + brake - wall,
        "scope": "shaft_minus_empty_minus_liquid_wall",
    }
