"""Isolated first impact of a finite sphere on a prescribed cylindrical wall.

A consistency experiment for slip and angular momentum. It does not post-correct
the film solver or pretend to know a real SPH parcel's spin or inertia.
"""

from math import copysign, fsum, hypot, isfinite, sqrt

from .cg_field import require
from .cg_fluid_audit import audit, config, restore
from .cg_phase import FRICTION
from .cg_phase_torque import axial
from .cg_refine import digest
from .mill_3d import ZERO, _add, _dot, _norm


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def first_hit(p, v, dt, a):
    """First outward root, with a separate disposition for coincident normals."""
    require(
        type(dt) in (int, float)
        and isfinite(dt)
        and dt > 0
        and 0 < a < 0.5
        and all(len(q) == 3 and all(isfinite(x) for x in q) for q in (p, v)),
        "Invalid state",
    )
    r, cap = 1 - a, 0.5 - a
    require(
        hypot(*p[:2]) <= r + 1e-10 and abs(p[2]) <= cap + 1e-10, "Initial penetration"
    )
    end = _add(p, v, dt)
    hits = []
    if hypot(*end[:2]) > r:
        speed2 = v[0] ** 2 + v[1] ** 2
        if speed2:
            b = p[0] * v[0] + p[1] * v[1]
            gap = max(0, r * r - p[0] ** 2 - p[1] ** 2)
            root = sqrt(b * b + speed2 * gap)
            t = gap / (b + root) if b > 0 else (root - b) / speed2
            if t <= dt + 1e-11:
                hits.append((min(t, dt), "radial"))
    if abs(end[2]) > cap and v[2]:
        t = (copysign(cap, v[2]) - p[2]) / v[2]
        if t <= dt + 1e-11:
            hits.append((min(dt, max(0, t)), "end"))
    if not hits:
        return None
    hits.sort()
    t, region = hits[0]
    if len(hits) > 1 and abs(hits[1][0] - t) < 1e-11:
        return {
            "region": "simultaneous",
            "time": t,
            "centre": _add(p, v, t),
            "another_plane": True,
        }
    q = _add(p, v, t)
    if region == "radial":
        r = hypot(*q[:2])
        n = (q[0] / r, q[1] / r, 0.0)
    else:
        n = (0.0, 0.0, copysign(1.0, q[2]))
    return {
        "region": region,
        "time": t,
        "centre": q,
        "normal": n,
        "another_plane": len(hits) > 1,
    }


def bounded_pair(s, t, ca, cb, m):
    """Maximum dissipation on a common tangent, enumerating interior and four edges."""
    require(
        m > 0 and ca >= 0 and cb >= 0 and all(isfinite(x) for x in (s, t, ca, cb, m)),
        "Bad slip bounds",
    )
    # The arms are mutually perpendicular. Off-diagonal coupling is translational.
    k, c = 3.5 / m, 1 / m
    det = k * k - c * c
    initial = ((k * s - c * t) / det, (k * t - c * s) / det)
    if abs(initial[0]) <= ca and abs(initial[1]) <= cb:
        return initial
    candidates = []
    for sign in (-1, 1):
        a, b = sign * ca, sign * cb
        candidates.extend(
            [
                (a, max(-cb, min(cb, (t - c * a) / k))),
                (max(-ca, min(ca, (s - c * b) / k)), b),
            ]
        )

    def dissipated(pair):
        x, y = pair
        return x * s + y * t - k * (x * x + y * y) / 2 - c * x * y

    return max(candidates, key=dissipated)


def rim_impact(p, v, q, a, m, omega, mu):
    r = hypot(*q[:2])
    er = (q[0] / r, q[1] / r, 0.0)
    along = (-er[1], er[0], 0.0)
    vr, vt = _dot(er, v), _dot(along, v)
    require(vr >= -1e-10 and q[2] * v[2] >= 0, "Not an outward rim contact")
    s, t = (r + a) * omega - vt, r * omega - vt
    j, b = bounded_pair(s, t, m * mu * max(0, vr), m * mu * abs(v[2]), m)
    vf = vt + (j + b) / m
    inertia = 0.4 * m * a * a
    spin = a * j
    orbital = m * (r * vf - axial(p, v))
    reaction = -((r + a) * j + r * b)
    work = -omega * reaction
    friction = s * j + t * b - (3.5 * (j * j + b * b) + 2 * j * b) / (2 * m)
    loss = 0.5 * m * (vr * vr + v[2] ** 2) + friction
    delta = 0.5 * m * (vf * vf - _dot(v, v)) + 0.5 * a * a * (j * j + b * b) / inertia
    return {
        "mismatch_nms": orbital + spin + reaction,
        "orbital_nms": orbital,
        "spin_nms": spin,
        "reaction_nms": reaction,
        "work_j": work,
        "energy_error_j": delta + loss - work,
        "loss_j": loss,
        "slip_j": friction,
        "slip_after_m_s": hypot(s - (3.5 * j + b) / m, t - (3.5 * b + j) / m),
    }


def impact(p, v, hit, a, m, omega, spin=ZERO, mu=FRICTION):
    require(
        0 < a < 0.5
        and 0 < m
        and 0 <= mu <= 1
        and len(spin) == 3
        and all(isfinite(x) for x in (*spin, omega, m)),
        "Bad contact parameters",
    )
    if hit["region"] == "simultaneous":
        require(tuple(spin) == ZERO, "Rim model assumes zero incoming spin")
        return rim_impact(p, v, hit["centre"], a, m, omega, mu)
    n, q = hit["normal"], hit["centre"]
    vn = _dot(v, n)
    require(vn >= -1e-10, "Inward approach")
    arm = _add(ZERO, n, a)
    wall = _add(q, arm)
    surface = (-omega * wall[1], omega * wall[0], 0.0)
    inertia = 0.4 * m * a * a
    # Zero normal restitution. Isotropic inertia gives a scalar inverse mass
    # for tangential velocity of the rotating contact point.
    slide = _add(v, n, -vn)
    relative = _add(surface, _add(slide, cross(spin, arm)), -1)
    relative = _add(relative, n, -_dot(relative, n))
    speed = _norm(relative)
    inv = 1 / m + a * a / inertia
    magnitude = min(mu * m * max(vn, 0.0), speed / inv)
    jt = _add(ZERO, relative, magnitude / speed if speed else 0.0)
    v1 = _add(slide, jt, 1 / m)
    w1 = _add(spin, cross(arm, jt), 1 / inertia)
    impulse = _add(jt, n, -m * vn)
    reaction = -axial(wall, impulse)
    orbital = m * (axial(q, v1) - axial(p, v))
    rotation = inertia * (w1[2] - spin[2])
    work = _dot(surface, impulse)
    friction = magnitude * (speed - 0.5 * magnitude * inv)
    loss = 0.5 * m * vn * vn + friction
    delta = 0.5 * (
        m * (_dot(v1, v1) - _dot(v, v)) + inertia * (_dot(w1, w1) - _dot(spin, spin))
    )
    return {
        "mismatch_nms": orbital + rotation + reaction,
        "orbital_nms": orbital,
        "spin_nms": rotation,
        "reaction_nms": reaction,
        "work_j": work,
        "energy_error_j": delta + loss - work,
        "loss_j": loss,
        "slip_j": friction,
        "slip_after_m_s": speed - magnitude * inv,
    }


def replay(raw):
    audit(raw)
    case = config(raw)
    speeds = {"forward": case.omega, "stationary": 0.0, "reverse": -case.omega}
    rows = {k: [] for k in speeds}
    count = {"radial": 0, "end": 0, "simultaneous": 0, "unresolved": 0}
    dual = 0
    for frame in raw["frames"][:-1]:
        grains, _, liq = restore(case, frame)
        for g in grains:
            liq.couple(g)
        a = liq.dx / 2
        for p, v, acc in zip(liq.p, liq.v, liq.forces(), strict=True):
            v = _add(v, acc, liq.dt)
            end = _add(p, v, liq.dt)
            if hypot(*end[:2]) <= 1 - a and abs(end[2]) <= 0.5 - a:
                continue
            hit = first_hit(p, v, liq.dt, a)
            if hit is None:
                count["unresolved"] += 1
                continue
            count[hit["region"]] += 1
            dual += int(hit["another_plane"] and hit["region"] != "simultaneous")
            for k, omega in speeds.items():
                rows[k].append(impact(p, v, hit, a, liq.mass, omega))
    modes = {}
    for k, data in rows.items():
        require(data, "No wall crossings")
        modes[k] = {
            "omega": speeds[k],
            "first_impacts": len(data),
            "sum": {
                name: fsum(r[name] for r in data)
                for name in (
                    "orbital_nms",
                    "spin_nms",
                    "reaction_nms",
                    "work_j",
                    "loss_j",
                    "slip_j",
                )
            },
            "max_abs": {
                name: max(abs(r[name]) for r in data)
                for name in ("mismatch_nms", "energy_error_j")
            },
            "sum_abs_nms": fsum(abs(r["mismatch_nms"]) for r in data),
        }
    return {
        "schema": "ft.phase.first-impact.1",
        "source": digest(raw),
        "counts": count,
        "two_crossings_in_free_flight": dual,
        "modes": modes,
        "initial_spin": 0,
        "continuous_history": False,
        "calibrated": False,
        "signed_off": False,
    }
