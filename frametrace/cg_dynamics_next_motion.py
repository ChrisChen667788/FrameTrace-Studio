"""Continuous impacts for finite spherical parcels. SI, uncalibrated research use."""

from dataclasses import dataclass, replace
from math import copysign, cos, dist, hypot, isfinite, sin, sqrt

from .cg_field import require
from .mill_3d import ZERO
from .mill_3d import _add as add
from .mill_3d import _dot as dot
from .mill_3d import _norm as norm

EPS = 1e-11


def mul(s, a):
    return s * a[0], s * a[1], s * a[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def finite(x):
    return type(x) in (float, int) and isfinite(x)


@dataclass(frozen=True)
class Ball:
    p: tuple
    v: tuple
    r: float
    m: float
    spin: tuple = ZERO

    def __post_init__(self):
        require(
            finite(self.r)
            and 0 < self.r < 0.5
            and finite(self.m)
            and self.m > 0
            and all(
                type(q) is tuple and len(q) == 3 and all(finite(x) for x in q)
                for q in (self.p, self.v, self.spin)
            ),
            "Invalid sphere",
        )

    @property
    def inertia(self):
        return 0.4 * self.m * self.r**2

    def energy(self):
        return 0.5 * (
            self.m * dot(self.v, self.v) + self.inertia * dot(self.spin, self.spin)
        )

    def angular(self):
        return add(mul(self.m, cross(self.p, self.v)), self.spin, self.inertia)

    def arm_velocity(self, d):
        return add(self.v, cross(self.spin, d))

    def impulse(self, d, j):
        return replace(
            self,
            v=add(self.v, j, 1 / self.m),
            spin=add(self.spin, cross(d, j), 1 / self.inertia),
        )


def radial_time(b):
    x, y, _ = b.p
    u, v, _ = b.v
    a = u * u + v * v
    k = x * u + y * v
    gap = (1 - b.r) ** 2 - x * x - y * y
    require(gap >= -EPS, "Outside radius")
    if not a:
        return None
    if abs(gap) < EPS and abs(k) < EPS:
        return None
    g = max(0.0, gap)
    root = sqrt(k * k + a * g)
    # Select the outgoing root, rationalised near the wall.
    return g / (root + k) if k > 0 else (root - k) / a


def cap_time(b):
    z = b.p[2]
    speed = b.v[2]
    require(abs(z) <= 0.5 - b.r + EPS, "Outside endcap")
    if not speed:
        return None
    return max(0.0, (copysign(0.5 - b.r, speed) - z) / speed)


def first_hit(b, dt):
    require(finite(dt) and dt >= 0, "Negative interval")
    tr, tc = radial_time(b), cap_time(b)
    t = min((v for v in (tr, tc) if v is not None), default=float("inf"))
    if t > dt:
        return None
    both = tr is not None and tc is not None and abs(tr - tc) <= EPS
    return t, ("rim" if both else "barrel" if t == tr else "cap")


def tangent(relative, inverse_mass, budget):
    """Sticking when affordable, sliding otherwise. Loss in contact frame."""
    require(
        finite(inverse_mass) and inverse_mass > 0 and finite(budget) and budget >= 0,
        "Invalid impact controls",
    )
    speed = norm(relative)
    amount = min(budget, speed / inverse_mass)
    if not speed:
        return ZERO, 0.0
    return mul(-amount / speed, relative), amount * (
        speed - 0.5 * inverse_mass * amount
    )


def contact(b, n, omega, mu, e, rim=False):
    require(
        all(finite(x) for x in (e, mu, omega))
        and 0 <= e <= 1
        and 0 <= mu <= 1
        and abs(norm(n) - 1) < EPS,
        "Bad wall law",
    )
    d = mul(b.r, n)
    q = add(b.p, d)
    wall = (-omega * q[1], omega * q[0], 0.0)
    speed = dot(b.v, n)
    require(speed > 0, "No incoming velocity")
    jn = (1 + e) * b.m * speed
    slip = add(add(b.arm_velocity(d), wall, -1), n, -speed)
    if rim:
        radius = hypot(*b.p[:2])
        require(radius > 0, "Rim needs a radial contact")
        t = (-b.p[1] / radius, b.p[0] / radius, 0.0)
        slip = mul(dot(slip, t), t)
    jt, loss = tangent(slip, 1 / b.m + b.r**2 / b.inertia, mu * jn)
    j = add(jt, n, -jn)
    after = b.impulse(d, j)
    impulse = cross(q, j)
    orbital = cross(b.p, j)
    spin_delta = mul(b.inertia, add(after.spin, b.spin, -1))
    work = omega * impulse[2]
    normal_loss = 0.5 * b.m * (1 - e**2) * speed**2
    return after, {
        "at": q,
        "normal": n,
        "j": j,
        "angular": impulse,
        "spin_change": spin_delta,
        "missing_without_spin": add(orbital, impulse, -1),
        "wall_work": work,
        "slip_loss": loss,
        "normal_loss": normal_loss,
        "power_error": work - dot(j, wall),
        "energy_error": after.energy() - b.energy() + loss + normal_loss - work,
        "angular_error": dist(after.angular(), add(b.angular(), impulse)),
    }


def travel(b, dt):
    """Free drift or sustained frictionless cylindrical support at grazing contact."""
    x, y, z = b.p
    vx, vy, vz = b.v
    radius = 1 - b.r
    if abs(hypot(x, y) - radius) < EPS and abs(x * vx + y * vy) < EPS and (vx or vy):
        phi = (x * vy - y * vx) / radius**2 * dt
        c, s = cos(phi), sin(phi)
        return replace(
            b,
            p=(c * x - s * y, s * x + c * y, z + vz * dt),
            v=(c * vx - s * vy, s * vx + c * vy, vz),
        )
    return replace(b, p=add(b.p, b.v, dt))


def drift(b, dt, omega, mu=0.08, e=0.0, limit=32):
    """Consume remaining flight after each contact, including the far endcap."""
    require(
        finite(dt) and dt > 0 and type(limit) is int and 1 <= limit <= 256,
        "Bad horizon",
    )
    require(
        all(finite(x) for x in (e, mu, omega)) and 0 <= e <= 1 and 0 <= mu <= 1,
        "Invalid material",
    )
    clock = 0.0
    events = []
    support = ZERO
    while clock < dt:
        hit = first_hit(b, dt - clock)
        step = hit[0] if hit else dt - clock
        end = travel(b, step)
        support = add(support, add(end.v, b.v, -1), b.m)
        clock += step
        b = end
        if not hit:
            break
        region = hit[1]
        x, y, _ = b.p
        normals = []
        if region != "cap":
            r = hypot(x, y)
            normals.append((x / r, y / r, 0.0))
        if region != "barrel":
            normals.append((0.0, 0.0, copysign(1.0, b.p[2])))
        for n in normals:
            require(len(events) < limit, "Unresolved impacts: refine the time step")
            b, info = contact(b, n, omega, mu, e, region == "rim")
            events.append(info | {"t": clock, "region": region})
    require(
        hypot(*b.p[:2]) <= 1 - b.r + EPS and abs(b.p[2]) <= 0.5 - b.r + EPS,
        "Escaped mill",
    )
    return b, events, support


def sphere_time(a, b, dt):
    """First approaching contact between linearly swept spheres."""
    require(finite(dt) and dt >= 0, "Bad time window")
    x, v = add(b.p, a.p, -1), add(b.v, a.v, -1)
    c = dot(x, x) - (a.r + b.r) ** 2
    require(c >= -EPS, "Initial overlap")
    k = dot(v, x)
    gap = k * k - dot(v, v) * max(c, 0.0)
    if k >= 0 or gap <= 0:
        return None
    t = max(0.0, c) / (sqrt(gap) - k)
    return t if t <= dt else None


def collide(a, b, e=0.0, mu=0.08):
    require(
        finite(mu)
        and 0 <= mu <= 1
        and finite(e)
        and 0 <= e <= 1
        and abs(dist(a.p, b.p) - a.r - b.r) < EPS,
        "Bad sphere contact",
    )
    n = mul(1 / (a.r + b.r), add(b.p, a.p, -1))
    da, db = mul(a.r, n), mul(-b.r, n)
    rel = add(a.arm_velocity(da), b.arm_velocity(db), -1)
    speed = dot(rel, n)
    require(speed > 0, "Separating spheres")
    inv = 1 / a.m + 1 / b.m
    normal = (1 + e) * speed / inv
    jt, loss = tangent(
        add(rel, n, -speed), inv + a.r**2 / a.inertia + b.r**2 / b.inertia, mu * normal
    )
    impulse = add(jt, n, -normal)
    return (
        a.impulse(da, impulse),
        b.impulse(db, mul(-1, impulse)),
        loss,
        0.5 * (1 - e**2) * speed**2 / inv,
    )


def swept_bounds(b, dt):
    require(finite(dt) and dt >= 0, "Bad sweep duration")
    return tuple(
        (min(x, x + v * dt) - b.r, max(x, x + v * dt) + b.r)
        for x, v in zip(b.p, b.v, strict=True)
    )


def candidates(balls, dt):
    """Sweep and prune along x, test the remaining two projected intervals."""
    bounds = [swept_bounds(b, dt) for b in balls]
    live = []
    for i in sorted(range(len(balls)), key=lambda k: bounds[k][0][0]):
        live = [j for j in live if bounds[j][0][1] >= bounds[i][0][0]]
        for j in live:
            if all(
                bounds[i][k][1] >= bounds[j][k][0]
                and bounds[i][k][0] <= bounds[j][k][1]
                for k in (1, 2)
            ):
                yield min(i, j), max(i, j)
        live.append(i)


def forecast(balls, dt, bonds=()):
    """Do not solve pre-existing DEM compression as a new impact."""
    bonded = {tuple(sorted(p)) for p in bonds}
    overlaps = []
    events = []
    for i, j in candidates(balls, dt):
        if (i, j) in bonded:
            continue
        a, b = balls[i], balls[j]
        depth = a.r + b.r - dist(a.p, b.p)
        if depth > EPS:
            overlaps.append((depth, i, j))
            continue
        t = sphere_time(a, b, dt)
        if t is None:
            continue
        aa, bb = (replace(x, p=add(x.p, x.v, t)) for x in (a, b))
        aa, bb, slip, loss = collide(aa, bb)
        events.append((t, i, j, slip, loss))
    return {
        "initial_overlap": sorted(overlaps, reverse=True),
        "possible": sorted(events),
    }
