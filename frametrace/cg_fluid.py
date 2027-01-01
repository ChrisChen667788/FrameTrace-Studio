"""Partially filled mill, SI. 3-D compressible SPH + bonded DEM.

All pressure and viscosity forces act in equal and opposite pairs. The coarse
points do not resolve the surface of individual grains. This is an uncalibrated
illustration of feedback. Never use for plant-performance estimates.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import chain, product
from math import dist, expm1, floor, fsum, hypot, isfinite, pi, sqrt

from .mill_3d import FPS, RHO, ZERO, _add, _charge, _contact, _dem, _norm, _sum
from .mill_surface import G, _fragments

HZ = 3840
OFFSETS = tuple(product((-1, 0, 1), repeat=3))
SOUND = 11.0
VISC = 0.018
SCHEMA = "frametrace.cg-fluid.v1"
CFL_LIMIT = 0.37
COMPRESSION_LIMIT = 1.55
MIN_DISTANCE = 1e-10


@dataclass(frozen=True)
class Case:
    _rates = (480, 768, 960)

    frames: int = 49
    across: int = 8
    fluid_hz: int = 480
    dem_hz: int = HZ
    wall_factor: float = 1.0
    contact_factor: float = 1.0
    seed: int = 17
    level: float = -0.48
    drag: float = 3.0
    strain: float = 0.006
    omega: float = 2.25
    buoyancy: bool = True

    def __post_init__(self):
        for n, low, high in (
            (self.frames, 2, 144),
            (self.across, 6, 12),
            (self.seed, 0, 2**32 - 1),
        ):
            if type(n) is not int or not low <= n <= high:
                raise ValueError("Invalid frame count, spacing or seed")
        if (
            type(self.fluid_hz) is not int
            or self.fluid_hz not in self._rates
            or type(self.dem_hz) is not int
            or self.dem_hz not in (HZ, 2 * HZ, 4 * HZ)
            or type(self.buoyancy) is not bool
        ):
            raise ValueError("Invalid time discretisation or buoyancy")
        for value, lo, hi in (
            (self.wall_factor, 1, 8),
            (self.contact_factor, 1, 8),
            (self.level, -0.62, -0.18),
            (self.drag, 0, 8),
            (self.strain, 0.001, 0.20),
            (self.omega, -3, 3),
        ):
            if (
                type(value) not in (int, float)
                or not isfinite(value)
                or not lo <= value <= hi
            ):
                raise ValueError("Invalid physical control")


def kernel(q):
    """Dimensionless 3-D cubic spline. Divide by pi h³ to normalise."""
    if q < 1:
        return 1 - 1.5 * q * q + 0.75 * q * q * q
    return 0.25 * (2 - q) ** 3 if q < 2 else 0.0


def gradient(q):
    """Positive magnitude of d(kernel)/dq."""
    return 3 * q - 2.25 * q * q if q < 1 else 0.75 * (2 - q) ** 2 if q < 2 else 0.0


def key(point, width):
    return tuple(floor(a / width) for a in point)


def near(table, point, width):
    x, y, z = key(point, width)
    for i, j, k in OFFSETS:
        yield from table.get((x + i, y + j, z + k), ())


class Liquid:
    def __init__(self, case):
        self.case = case
        self.dx = h = 1 / case.across
        self.mass = RHO * h**3
        self.dt = 1 / case.fluid_hz
        self.p = []
        n = case.across
        for i, j, k in product(range(-n, n), range(-n, 0), range(n)):
            x, y, z = (i + 0.5) * h, (j + 0.5) * h, (k + 0.5) * h - 0.5
            if y <= case.level and hypot(x, y) <= 1 - 0.5 * h:
                self.p.append((x, y, z))
        self.v = [ZERO] * len(self.p)
        self.wall = ZERO
        self.exchange = self.lift = self.dissipated = 0.0
        self.peak_cfl = self.peak_ratio = self.peak_speed = 0.0
        self.rebuild()

    def rebuild(self):
        """Pair once using 2h cells. Only particles carry liquid mass."""
        self.pairs = []
        h, m = self.dx, self.mass
        density = m / (pi * h**3)
        self.rho = [density] * len(self.p)
        width = 2 * h
        scale = pi * h**4
        cells = [key(pos, width) for pos in self.p]
        self.bins = {cell: [] for cell in cells}
        # Keep bucket references, not particle indices. Each bucket grows only
        # after its new point is processed, exactly as in the incremental walk.
        adjacent = {
            (x, y, z): [
                bucket
                for i, j, k in OFFSETS
                if (bucket := self.bins.get((x + i, y + j, z + k))) is not None
            ]
            for x, y, z in self.bins
        }
        for i, (pos, cell) in enumerate(zip(self.p, cells, strict=True)):
            for j in chain.from_iterable(adjacent[cell]):
                r = dist(pos, self.p[j])
                if r >= width:
                    continue
                if r < MIN_DISTANCE:
                    raise ArithmeticError("Coincident SPH samples")
                q = r / h
                term = density * kernel(q)
                self.rho[i] += term
                self.rho[j] += term
                self.pairs.append((i, j, r, gradient(q) / scale))
            self.bins[cell].append(i)
        self.peak_ratio = max(self.peak_ratio, max(self.rho) / RHO)
        if self.peak_ratio > COMPRESSION_LIMIT:
            raise ArithmeticError("Excessive SPH compression")

    def couple(self, g):
        """Kernel-averaged immersion and exactly reciprocal drag + lift impulse."""
        h = self.dx
        raw = [
            (i, kernel(dist(g.p, self.p[i]) / h) / pi)
            for i in near(self.bins, g.p, 2 * h)
        ]
        total = fsum(w for i, w in raw)
        if not total:
            return ZERO
        weights = [(i, w / total) for i, w in raw if w > 0]
        wet = min(1.0, total)
        inverse = 1 / g.mass + fsum(w * w for i, w in weights) / self.mass
        avg = _sum(_add(ZERO, self.v[i], w) for i, w in weights)
        rate = self.case.drag * g.mass * inverse * wet
        beta = -expm1(-rate * self.dt) / inverse
        relative = _add(avg, g.v, -1)
        drag = _add(ZERO, relative, beta)
        lift = wet * RHO * (g.mass / g.rho) * G * self.dt if self.case.buoyancy else 0.0
        impulse = _add(drag, (0.0, lift, 0.0))
        g.v = _add(g.v, impulse, 1 / g.mass)
        for i, w in weights:
            self.v[i] = _add(self.v[i], impulse, -w / self.mass)
        self.exchange += _norm(drag)
        self.lift += lift
        self.dissipated += (beta - 0.5 * inverse * beta * beta) * _norm(relative) ** 2
        return impulse

    def forces(self):
        """Free surface has zero ambient pressure. No tension or ghost gas."""
        v, p, rho, m, h = self.v, self.p, self.rho, self.mass, self.dx
        a = [[0.0, -G, 0.0] for _ in v]
        pressure = [SOUND**2 * max(0.0, r - RHO) / (r * r) for r in rho]
        for i, j, d, w in self.pairs:
            repulse = m * w * (pressure[i] + pressure[j]) / d
            friction = (
                4 * VISC * m * w * d / ((rho[i] + rho[j]) * (d * d + 0.01 * h * h))
            )
            for k in (0, 1, 2):
                b = repulse * (p[i][k] - p[j][k]) + friction * (v[j][k] - v[i][k])
                a[i][k] += b
                a[j][k] -= b
        return a

    def bound(self, pos, v):
        """Slip wall with inelastic outward-normal impact. Keep its reaction."""
        x, y, z = pos
        r = hypot(x, y)
        limit = 1 - 0.5 * self.dx
        if r > limit:
            normal = x / r, y / r, 0.0
            v = _add(v, normal, -max(0.0, v[0] * normal[0] + v[1] * normal[1]))
            x, y = normal[0] * limit, normal[1] * limit
        cap = 0.5 - 0.5 * self.dx
        if abs(z) > cap:
            if z * v[2] > 0:
                v = (v[0], v[1], 0.0)
            z = max(-cap, min(cap, z))
        return (x, y, z), v

    def advance(self):
        for i, (p, v, a) in enumerate(zip(self.p, self.v, self.forces(), strict=True)):
            unbounded = _add(v, a, self.dt)
            self.peak_speed = max(self.peak_speed, _norm(unbounded))
            self.peak_cfl = (SOUND + self.peak_speed) * self.dt / self.dx
            if not self.peak_cfl < CFL_LIMIT:
                raise ArithmeticError("Fluid CFL exceeded")
            self.p[i], self.v[i] = self.bound(_add(p, unbounded, self.dt), unbounded)
            self.wall = _add(self.wall, _add(self.v[i], unbounded, -1), self.mass)
        self.rebuild()

    def momentum(self):
        return _add(ZERO, _sum(self.v), self.mass)

    def state(self):
        return [[*p, *v, r] for p, v, r in zip(self.p, self.v, self.rho, strict=True)]


def grid():
    x = [(i + 0.5) / 24 - 1 for i in range(48)]
    z = [(j + 0.5) / 24 - 0.5 for j in range(24)]
    return x, z, [-sqrt(1 - a * a) for a in x]


def surface(liquid):
    """Rendering envelope only. Unsupported vertices collapse onto the bed."""
    x, z, bed = grid()
    y = [bed.copy() for _ in z]
    h = liquid.dx
    for px, py, pz in liquid.p:
        for j in range(
            max(0, floor(24 * (pz + 0.5 - h))), min(24, 1 + floor(24 * (pz + 0.5 + h)))
        ):
            for i in range(
                max(0, floor(24 * (px + 1 - h))), min(48, 1 + floor(24 * (px + 1 + h)))
            ):
                d = (px - x[i]) ** 2 + (pz - z[j]) ** 2
                if d < h * h:
                    roof = py + 0.5 * h - d / (1.20 * h)
                    y[j][i] = max(y[j][i], min(-bed[i], roof))
    return y


def liner_delta(g, case):
    """Stiffer radial liner at the same damping ratio, unchanged ore bonds.

    The original contact takes K*d and sqrt(K*m). Passing a*d and a*m
    to that force law evaluates stiffness a*K without changing actual mass.
    Subtract the baseline force at the identical pre-step velocity.
    """
    x, y, _ = g.p
    r = sqrt(x * x + y * y)
    overlap = r + g.r - 1
    if overlap <= 0:
        return None
    n = (-x / r, -y / r, 0.0)
    relative = _add(g.v, (-case.omega * y, case.omega * x, 0), -1)
    a = case.wall_factor
    base = _contact(n, overlap, relative, g.mass)
    stiff = _contact(n, a * overlap, relative, a * g.mass)
    return _add(stiff, base, -1)


def contact_deltas(grains, bonds, factor):
    """Change non-bonded penalty only. Apply equal and opposite corrections."""
    for i, g in enumerate(grains):
        x, y, z = g.p
        for j in range(i + 1, len(grains)):
            b = grains[j]
            dx = x - b.p[0]
            if abs(dx) > 0.16:
                continue
            dy, dz = y - b.p[1], z - b.p[2]
            d2 = dx * dx + dy * dy + dz * dz
            radius = g.r + b.r
            if d2 >= radius * radius or (i, j) in bonds:
                continue
            d = sqrt(d2)
            if d < 1e-10:
                raise ArithmeticError("Coincident grains")
            n = (dx / d, dy / d, dz / d)
            m = g.mass * b.mass / (g.mass + b.mass)
            v = _add(g.v, b.v, -1)
            delta = _add(
                _contact(n, factor * (radius - d), v, factor * m),
                _contact(n, radius - d, v, m),
                -1,
            )
            yield g, delta, False
            yield b, _add(ZERO, delta, -1), False


def solid_step(grains, bonds, case, tick, events):
    # Cancel the old flooded solver's constant buoyancy in both the particles
    # and the external ledger. Only the reciprocal SPH coupling provides lift.
    offset = 0.0
    dt = 1 / case.dem_hz
    corrections = []
    for g in grains:
        dv = G * RHO / g.rho / case.dem_hz
        g.v = (g.v[0], g.v[1] - dv, g.v[2])
        offset += g.mass * dv
        if case.wall_factor != 1:
            correction = liner_delta(g, case)
            if correction:
                corrections.append((g, correction, True))
    if case.contact_factor != 1:
        corrections.extend(contact_deltas(grains, bonds, case.contact_factor))
    ext, overlap = _dem(
        grains, bonds, case.strain, case.omega, dt, tick / case.dem_hz, events
    )
    # Symplectic Euler: a force increment changes both v and the end position.
    for g, force, external in corrections:
        g.v = _add(g.v, force, dt / g.mass)
        g.p = _add(g.p, force, dt * dt / g.mass)
        if external:
            ext = _add(ext, force, dt)
        if _norm(g.v) * dt >= 0.1 * g.r:
            raise ArithmeticError("Excessive DEM displacement after liner correction")
    return _add(ext, (0.0, -offset, 0.0)), overlap


def integrate(case, liquid, grains, bonds, tick, external, events, capture=None):
    """Advance an entire output interval from the supplied physical state."""
    peak_overlap = 0.0
    fluid_mass = len(liquid.p) * liquid.mass
    for _ in range(case.fluid_hz // FPS):
        for g in grains:
            liquid.couple(g)
        liquid.advance()
        external = _add(external, (0.0, -G * liquid.dt * fluid_mass, 0.0))
        for _ in range(case.dem_hz // case.fluid_hz):
            ext, overlap = solid_step(grains, bonds, case, tick, events)
            peak_overlap = max(overlap, peak_overlap)
            external = _add(external, ext)
            tick += 1
            if capture:
                capture(tick, grains)
    return tick, external, peak_overlap


def _factor(value):
    # Preset factors often arrive as integers in Python and floats via argparse.
    # Give equal physical controls one spelling in the exported JSON.
    return int(value) if value == int(value) else value


def simulate(case=Case(), capture=None):
    grains, bonds = _charge(case.seed)
    liquid = Liquid(case)
    fluid_mass = len(liquid.p) * liquid.mass
    mass = fsum(g.mass for g in grains)

    def total():
        return _add(liquid.momentum(), _sum(_add(ZERO, g.v, g.mass) for g in grains))

    initial = total()
    external = ZERO
    tick = 0
    error = peak_overlap = 0.0
    events, rows = [], []
    if capture:
        capture(0, grains)
    for frame in range(case.frames):
        if frame:
            tick, external, overlap = integrate(
                case, liquid, grains, bonds, tick, external, events, capture
            )
            peak_overlap = max(peak_overlap, overlap)
        residual = _add(total(), _add(initial, _add(external, liquid.wall)), -1)
        error = max(error, _norm(residual))
        if not error < 1e-6 or len(bonds) + len(events) != 72:
            raise ArithmeticError("Impulse or bond ledger failed")
        row = {
            "t": frame / FPS,
            "particles": [g.row(i) for i, g in enumerate(grains)],
            "bonds": [list(pair) for pair in bonds],
            "fluid": liquid.state(),
            "y": surface(liquid),
            "external_ns": _add(external, liquid.wall),
            "residual_ns": residual,
        }
        row["components"] = _fragments(row)
        rows.append(row)
    x, z, bed = grid()
    return {
        "schema": SCHEMA,
        "calibrated": False,
        "fps": FPS,
        "x": x,
        "z": z,
        "bed": bed,
        "dx": liquid.dx,
        "omega": case.omega,
        "strain": case.strain,
        "seed": case.seed,
        "drag": case.drag,
        "buoyancy": case.buoyancy,
        "level": case.level,
        "fluid_hz": case.fluid_hz,
        "step_hz": case.dem_hz,
        "wall_factor": _factor(case.wall_factor),
        "contact_factor": _factor(case.contact_factor),
        "events": events,
        "frames": rows,
        "stats": {
            "fluid_samples": len(liquid.p),
            "liquid_mass_kg": fluid_mass,
            "solid_mass_kg": mass,
            "max_impulse_error_ns": error,
            "max_overlap_m": peak_overlap,
            "max_cfl": liquid.peak_cfl,
            "max_density_ratio": liquid.peak_ratio,
            "drag_impulse_norms_ns": liquid.exchange,
            "buoyancy_impulse_ns": liquid.lift,
            "drag_loss_j": liquid.dissipated,
            "broken": len(events),
            "released_j": fsum(e["released_j"] for e in events),
            "remaining": len(bonds),
            "fragments": len(rows[-1]["components"]),
        },
        "limits": [
            "synthetic SI example",
            "3D SPH, coarse free boundary, slip fluid wall",
            "unresolved wet drag and buoyancy, no pore exclusion",
            "bonded spheres, no spin",
            "single-valued rendering envelope only",
        ],
    }
