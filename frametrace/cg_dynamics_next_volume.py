"""Independent geometric immersion and moment-preserving sparse lift reference."""

from itertools import combinations
from math import dist, fsum, hypot, pi, sqrt

from . import cg_fluid as sph
from .cg_dynamics_next_motion import ZERO, Ball, add, cross, dot, finite, mul, norm
from .cg_field import require
from .cg_phase_surface import DEFAULT_RADIUS


def sphere_volume(r):
    require(finite(r) and r > 0, "Invalid radius")
    return 4 * pi * r**3 / 3


def cap(r, level):
    """Volume below a horizontal plane relative to a sphere centre."""
    require(finite(level), "Invalid plane")
    sphere_volume(r)
    h = max(0, min(2 * r, level + r))
    return pi * h * h * (r - h / 3)


def intervals(items):
    """Disjoint union, preserving dry gaps and rejecting reversed bounds."""
    output = []
    for lo, hi in sorted(items):
        require(finite(lo) and finite(hi) and lo < hi, "Bad wet column")
        if not output or lo > output[-1][1]:
            output.append([lo, hi])
        else:
            output[-1][1] = max(hi, output[-1][1])
    return output


def wet_column(x, z, centres, radius):
    require(abs(x) <= 1 and abs(z) <= 0.5, "Out of domain")
    limit = sqrt(1 - x * x)
    values = []
    for i, (px, py, pz) in centres:
        q = radius**2 - (x - px) ** 2 - (z - pz) ** 2
        if q <= 0:
            continue
        d = sqrt(q)
        lo, hi = max(-limit, py - d), min(limit, py + d)
        if lo < hi:
            values.append((lo, hi))
    return intervals(values)


def intersect(lo, hi, layers):
    """Length, signed first moment about y=0, and roof-only excess."""
    length = moment = 0.0
    for a, b in layers:
        l, h = max(lo, a), min(hi, b)
        if h > l:
            length += h - l
            moment += 0.5 * (h * h - l * l)
    roof = max(0, min(hi, layers[-1][1]) - lo) if layers else 0.0
    return length, moment, max(0, roof - length)


def displace(ball, centres, support, resolution):
    """Midpoint disk quadrature with exact vertical intersections per ray."""
    require(
        type(resolution) is int
        and 4 <= resolution <= 96
        and finite(support)
        and 0 < support < 1,
        "Invalid sampling",
    )
    x0, y0, z0 = ball.p
    width = 2 * ball.r / resolution
    positions = [(i + 0.5) * width - ball.r for i in range(resolution)]
    solid = wet = extra = 0.0
    moment = ZERO
    split = 0
    for u in positions:
        for v in positions:
            square = ball.r**2 - u * u - v * v
            if square <= 0:
                continue
            d = sqrt(square)
            solid += 2 * d
            x, z = x0 + u, z0 + v
            if abs(x) > 1 or abs(z) > 0.5:
                continue
            layers = wet_column(x, z, centres, support)
            if len(layers) > 1:
                split += 1
            length, integral, bias = intersect(y0 - d, y0 + d, layers)
            wet += length
            extra += bias
            moment = add(moment, (length * x, integral, length * z))
    # Normalise by the quadrature of the full sphere, retaining its raw error.
    volume = sphere_volume(ball.r)
    return {
        "volume_m3": volume * wet / solid,
        "fraction": wet / solid,
        "centroid": mul(1 / wet, moment) if wet else None,
        "hidden_air_m3": volume * extra / solid,
        "multi_rays": split,
        "full_sphere_bias_m3": solid * width**2 - volume,
    }


def candidates(liquid, ball, radius_h=DEFAULT_RADIUS):
    require(finite(radius_h) and 0.5 <= radius_h <= 1, "Bad support")
    return [
        (i, p)
        for i, p in enumerate(liquid.p)
        if (p[0] - ball.p[0]) ** 2 + (p[2] - ball.p[2]) ** 2
        < (radius_h * liquid.dx + ball.r) ** 2
    ]


def buoyancy(ball, submerged, dt):
    v, c = submerged["volume_m3"], submerged["centroid"]
    require(
        finite(dt)
        and dt > 0
        and 0 <= v <= sphere_volume(ball.r) + 1e-12
        and (v == 0 and c is None or v > 0 and dist(c, ball.p) <= ball.r + 1e-10),
        "Invalid submerged centroid",
    )
    return (
        (ZERO, ZERO)
        if not v
        else (add(c, ball.p, -1), (0.0, sph.G * sph.RHO * v * dt, 0.0))
    )


def stencil(target, centres):
    """Find nonnegative x,z barycentric weights. No extrapolation outside the hull."""
    tx, _, tz = target
    points = {}
    for i, (x, y, z) in sorted(centres, key=lambda t: dist(target, t[1])):
        if (x - tx) ** 2 + (z - tz) ** 2 <= 1e-24:
            return [(i, 1.0)]
        points.setdefault((x, z), i)
    ranked = list(points)[:12]
    for a, b in combinations(ranked, 2):
        u, v = b[0] - a[0], b[1] - a[1]
        dx, dz = tx - a[0], tz - a[1]
        t = (dx * u + dz * v) / (u * u + v * v)
        if 0 < t < 1 and hypot(dx - t * u, dz - t * v) < 1e-12:
            return [(points[a], 1 - t), (points[b], t)]
    for a, b, c in combinations(ranked, 3):
        u, v = b[0] - a[0], b[1] - a[1]
        p, q = c[0] - a[0], c[1] - a[1]
        det = u * q - v * p
        if abs(det) < 1e-15:
            continue
        x, z = tx - a[0], tz - a[1]
        s, t = (x * q - z * p) / det, (u * z - v * x) / det
        if min(s, t, 1 - s - t) >= 0:
            return [(points[a], 1 - s - t), (points[b], s), (points[c], t)]
    return None


def reciprocal(ball, liquid, submerged, dt, weights):
    """Virtual single-body impulse. Never modifies neighbours or film state."""
    arm, j = buoyancy(ball, submerged, dt)
    require(
        weights
        and len({i for i, w in weights}) == len(weights)
        and all(
            type(i) is int and 0 <= i < len(liquid.p) and finite(w) and 0 <= w <= 1
            for i, w in weights
        )
        and abs(fsum(w for _, w in weights) - 1) < 1e-10,
        "Non-convex stencil",
    )
    body = ball.impulse(arm, j)
    reaction = ZERO
    moment = add(body.angular(), ball.angular(), -1)
    work = body.energy() - ball.energy()
    for i, w in weights:
        f = mul(-w, j)
        reaction = add(reaction, f)
        moment = add(moment, cross(liquid.p[i], f))
        work += dot(f, liquid.v[i]) + dot(f, f) / (2 * liquid.mass)
    require(
        norm(moment) < 1e-10 and dist(reaction, mul(-1, j)) < 1e-10,
        "Incorrect angular or linear return",
    )
    return {
        "liquid_impulse_ns": reaction,
        "spin_delta_rad_s": add(body.spin, ball.spin, -1),
        "torque_error_nms": norm(moment),
        "exchange_work_j": work,
    }


def profile(liquid, grains, resolution, radius_h=DEFAULT_RADIUS):
    result = []
    for i, g in enumerate(grains):
        b = Ball(g.p, g.v, g.r, g.mass)
        near = candidates(liquid, b, radius_h)
        sub = displace(b, near, liquid.dx * radius_h, resolution)
        stencil_weights = None
        receipt = None
        if sub["centroid"] is not None:
            support = [(j, p) for j, p in near if dist(p, b.p) < b.r + 2 * liquid.dx]
            stencil_weights = stencil(sub["centroid"], support)
            if stencil_weights:
                receipt = reciprocal(b, liquid, sub, liquid.dt, stencil_weights)
        result.append(sub | {"id": i, "weights": stencil_weights, "exchange": receipt})
    return result
