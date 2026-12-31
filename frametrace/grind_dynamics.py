"""Planar rigid-disc mill, SI units. Example parameters, not calibrated ore data.

Sequential contact impulses with Coulomb friction, a rotating boundary and
half-round lifters. Fracture is a single-generation, energy-triggered surrogate.
Mass is for a constant-thickness slice; the discs are not 3-D spheres.
"""

from dataclasses import dataclass
from math import ceil, cos, fsum, hypot, pi, sin, sqrt, tau
from random import Random

OMEGA = 2.25
LIFTERS = 8
LIFTER_RADIUS = 0.06
THICKNESS = 0.06
GRAVITY = 9.81
CELL = 0.115
DENSITY = {"ball": 7800.0, "ore": 3200.0, "fragment": 3200.0}
STRENGTH = 2.25  # specific normal energy dissipated at impact, J/kg
SWEEPS = 4


@dataclass(slots=True)
class _Disc:
    id: int
    kind: str
    x: float
    y: float
    r: float
    mass: float
    vx: float = 0.0
    vy: float = 0.0
    angle: float = 0.0
    spin: float = 0.0

    def sample(self):
        return {k: getattr(self, k) for k in self.__slots__}


def _initial(seed):
    rng = Random(seed)
    discs = []
    for row in range(13):
        y = (row - 9) * 0.097
        for col in range(-9, 10):
            x = (col + 0.5 * (row % 2)) * 0.112
            if x * x + y * y > 0.88**2:
                continue
            kind = "ball" if rng.random() < 0.53 else "ore"
            r = (
                rng.choice((0.039, 0.046, 0.054))
                if kind == "ball"
                else rng.uniform(0.032, 0.051)
            )
            mass = pi * r**2 * THICKNESS * DENSITY[kind]
            discs.append(
                _Disc(len(discs), kind, x, y, r, mass, angle=rng.uniform(-pi, pi))
            )
    return discs


def _ribs(t):
    return [
        (cos(OMEGA * t + i * tau / LIFTERS), sin(OMEGA * t + i * tau / LIFTERS))
        for i in range(LIFTERS)
    ]


def _pairs(discs):
    # Bin size exceeds the maximum contact distance, so each pair occurs once.
    bins = {}
    for a in discs:
        k = int((a.x + 1) / CELL) + 32 * int((a.y + 1) / CELL)
        for n in (k - 33, k - 32, k - 31, k - 1, k, k + 1, k + 31, k + 32, k + 33):
            for b in bins.get(n, ()):
                dx, dy = a.x - b.x, a.y - b.y
                d2 = dx * dx + dy * dy
                if d2 < (a.r + b.r) ** 2:
                    yield a, b, dx, dy, sqrt(d2)
        bins.setdefault(k, []).append(a)


def _impact(a, b, nx, ny, depth, dt):
    """Normal points into a. Return approach speed and lost normal energy."""
    ia = 1.0 / a.mass
    if b is None:
        ib = 0.0
        bx, by = -OMEGA * (a.y - (a.r - depth) * ny), OMEGA * (a.x - (a.r - depth) * nx)
        bs = 0.0
        mu, restitution = 0.65, 0.36
    else:
        ib = 1.0 / b.mass
        bx, by, bs = b.vx, b.vy, b.spin * b.r
        mu, restitution = 0.42, 0.47
    reduced = 1.0 / (ia + ib)
    # Mass-weighted projection clears contact; a small capped velocity bias
    # resists cumulative compression in sustained stacks.
    a.x += nx * depth * reduced * ia
    a.y += ny * depth * reduced * ia
    if b is not None:
        b.x -= nx * depth * reduced * ib
        b.y -= ny * depth * reduced * ib
    dx, dy = a.vx - bx, a.vy - by
    speed = -(dx * nx + dy * ny)
    bias = min(0.48, 0.30 * depth / dt)
    if speed <= -bias:
        return 0.0, 0.0
    if speed < 0.2:
        restitution = 0.0
    normal = (speed + max(bias, restitution * speed)) * reduced
    # I=mr²/2 for discs, so the tangential inverse mass is 3x the normal one.
    slip = dy * nx - dx * ny - a.spin * a.r - bs
    tangent = max(-mu * normal, min(mu * normal, -slip * reduced / 3))
    jx, jy = normal * nx - tangent * ny, normal * ny + tangent * nx
    a.vx += jx * ia
    a.vy += jy * ia
    a.spin -= 2 * tangent * ia / a.r
    if b is not None:
        b.vx -= jx * ib
        b.vy -= jy * ib
        b.spin -= 2 * tangent * ib / b.r
    return speed, 0.5 * reduced * max(
        0.0, speed**2 - max(bias, restitution * speed) ** 2
    )


def _contacts(discs, ribs):
    for a, b, dx, dy, d in _pairs(discs):
        nx, ny = (dx / d, dy / d) if d else (1.0, 0.0)
        yield a, b, nx, ny, a.r + b.r - d, "disc"
    for a in discs:
        if a.x * a.x + a.y * a.y < 0.88**2:
            continue
        for lx, ly in ribs:
            dx, dy = a.x - lx, a.y - ly
            d2 = dx * dx + dy * dy
            if d2 < (a.r + LIFTER_RADIUS) ** 2:
                d = sqrt(d2)
                nx, ny = (dx / d, dy / d) if d else (-lx, -ly)
                yield a, None, nx, ny, a.r + LIFTER_RADIUS - d, "lifter"
        d = hypot(a.x, a.y)
        if d > 1 - a.r:
            yield a, None, -a.x / d, -a.y / d, d + a.r - 1, "liner"


def _settle(discs, ribs):
    """Polish positions at sample times without writing fictitious velocities.

    This geometric pass uses symmetric over-relaxation, not mass-weighted
    dynamics. It can change positions and potential energy. Return the largest
    displacement for reporting alongside the final contact residual.
    """
    before = [(a.x, a.y) for a in discs]
    for _ in range(132):
        peak = 0.0
        for a, b, nx, ny, depth, kind in _contacts(discs, ribs):
            peak = max(peak, depth)
            if b is None:
                a.x += nx * depth
                a.y += ny * depth
            else:
                u = 0.72 * depth
                a.x += nx * u
                a.y += ny * u
                b.x -= nx * u
                b.y -= ny * u
        if peak < 0.00025:
            break
    return max(hypot(a.x - x, a.y - y) for a, (x, y) in zip(discs, before, strict=True))


def _split(a, discs, ribs, first, normal, energy):
    """Only split when both children fit without overlapping neighbours.

    Equal-area discs preserve slice mass. At contact, tangent children have
    combined inertia 3/4 m r² about the parent centre, including parallel axes.
    Their initial rigid spin preserves angular momentum. A small separating
    speed draws from the *lost* normal energy above the fracture threshold.
    """
    if a.kind != "ore" or energy <= STRENGTH * a.mass:
        return []
    r = a.r / sqrt(2.0)
    neighbours = [
        b
        for b in discs
        if b is not a and (a.x - b.x) ** 2 + (a.y - b.y) ** 2 < (2 * r + b.r) ** 2
    ]
    spin = a.spin * (2.0 / 3.0)
    eject = sqrt(0.3 * (energy / a.mass - STRENGTH))
    for i in (0, 1, -1, 2, -2, 3, -3, 4):
        theta = pi / 2 + i * pi / 8
        sx = cos(theta) * normal[0] - sin(theta) * normal[1]
        sy = sin(theta) * normal[0] + cos(theta) * normal[1]
        children = []
        for sign in (-1, 1):
            ox, oy = sign * r * sx, sign * r * sy
            x, y = a.x + ox, a.y + oy
            if x * x + y * y > (1 - r) ** 2:
                break
            if any(
                (x - lx) ** 2 + (y - ly) ** 2 < (r + LIFTER_RADIUS) ** 2
                for lx, ly in ribs
            ):
                break
            if any(
                (x - b.x) ** 2 + (y - b.y) ** 2 < (r + b.r) ** 2 for b in neighbours
            ):
                break
            vx = a.vx - spin * oy + sign * sx * eject
            vy = a.vy + spin * ox + sign * sy * eject
            children.append(
                _Disc(
                    first + len(children),
                    "fragment",
                    x,
                    y,
                    r,
                    a.mass / 2,
                    vx,
                    vy,
                    a.angle,
                    spin,
                )
            )
        if len(children) == 2:
            return children
    return []


def simulate(frames=96, fps=24, seed=17, *, min_hz=288):
    """Return a JSON-ready cache. The first visible frame is t=0, +y is up.

    Frames and event frames are 1-based. For a substep break, frame denotes
    the first visible sample *after* the break. time_s gives its numerical time.
    Warm-up advances unbreakable feed. stats.impacts counts impulse evaluations
    at >=1 m/s during recording; these are not unique contacts. Residuals are
    sampled at output times, not continuously. This dry model has no drag.
    min_hz rounds up to a whole number of substeps per visible frame.
    """
    if type(frames) is not int or not 1 <= frames <= 720:
        raise ValueError("frames must be an integer in [1,720]")
    if type(fps) is not int or not 12 <= fps <= 120 or type(seed) is not int:
        raise ValueError("expected integer seed and integer fps in [12,120]")
    if type(min_hz) is not int or not 288 <= min_hz <= 1152:
        raise ValueError("min_hz must be an integer in [288,1152]")
    n = ceil(min_hz / fps)
    dt = 1 / (fps * n)
    warm = round(1.5 / dt)
    discs = _initial(seed)
    initial_mass = fsum(d.mass for d in discs)
    next_id = len(discs)
    rows, events = [], []
    impacts = {"disc": 0, "lifter": 0, "liner": 0}
    max_speed = max_overlap = mass_error = max_shift = 0.0
    for step in range(1 - warm, (frames - 1) * n + 1):
        ribs = _ribs(step * dt)
        for a in discs:
            a.vy -= GRAVITY * dt
            a.x += a.vx * dt
            a.y += a.vy * dt
            a.angle += a.spin * dt
        candidates = {}
        for _ in range(SWEEPS):
            for a, b, nx, ny, depth, kind in _contacts(discs, ribs):
                speed, lost = _impact(a, b, nx, ny, depth, dt)
                if step <= 0 or speed < 1.0:
                    continue
                impacts[kind] += 1
                max_speed = max(max_speed, speed)
                # Assign the energy once; in ore/ore contacts try the lighter.
                ore = None
                if a.kind == "ore":
                    ore = a
                if b and b.kind == "ore" and (ore is None or b.mass < ore.mass):
                    ore = b
                if (
                    ore
                    and lost > STRENGTH * ore.mass
                    and (ore.id not in candidates or lost > candidates[ore.id][0])
                ):
                    other = a if ore is b else b
                    candidates[ore.id] = (
                        lost,
                        ore,
                        (nx, ny),
                        speed,
                        other.id if other else kind,
                    )
        for lost, ore, normal, speed, other in candidates.values():
            parts = _split(ore, discs, ribs, next_id, normal, lost)
            if not parts:
                continue
            events.append(
                {
                    "frame": 1 + (step + n - 1) // n,
                    "time_s": step * dt,
                    "parent": ore.id,
                    "children": [d.id for d in parts],
                    "x": ore.x,
                    "y": ore.y,
                    "mass": ore.mass,
                    "other": other,
                    "impact_m_s": speed,
                    "lost_j": lost,
                    "threshold_j": STRENGTH * ore.mass,
                }
            )
            discs.remove(ore)
            discs.extend(parts)
            next_id += 2
        if step >= 0 and step % n == 0:
            max_shift = max(max_shift, _settle(discs, ribs))
            rows.append([a.sample() for a in discs])
            mass_error = max(
                mass_error, abs(fsum(a.mass for a in discs) - initial_mass)
            )
            for _, _, _, _, depth, _ in _contacts(discs, ribs):
                max_overlap = max(max_overlap, depth)
    return {
        "frames": rows,
        "events": events,
        "fps": fps,
        "seed": seed,
        "omega": OMEGA,
        "lifters": LIFTERS,
        "lifter_radius": LIFTER_RADIUS,
        "radius": 1.0,
        "thickness": THICKNESS,
        "strength_j_kg": STRENGTH,
        "stats": {
            "impacts": impacts,
            "peak_impact_m_s": max_speed,
            "fractures": len(events),
            "mass_kg": initial_mass,
            "mass_error_kg": mass_error,
            "max_sample_overlap_m": max_overlap,
            "max_polish_displacement_m": max_shift,
            "substeps": n,
            "warmup_s": warm * dt,
        },
    }
