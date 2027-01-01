"""Small three-dimensional, fully flooded mill demonstration in SI.

Cohesive spring clusters and a single-phase D3Q19 lattice exchange impulses.
The fixed fluid boundary deliberately isolates the response to moving grains.
The liner drives the particles only. No plant parameter fitting or certification.
See docs/production-workshop/mill-3d.md for assumptions and references.
"""

from dataclasses import dataclass
from itertools import combinations, product
from math import expm1, floor, fsum, isfinite, pi, sqrt
from random import Random

ZERO = (0.0, 0.0, 0.0)
RHO = 1200.0
FPS = 24
FLUID_HZ = 192
STIFFNESS = 800_000.0
TAU = 0.62
C = [v for v in product((-1, 0, 1), repeat=3) if sum(map(abs, v)) <= 2]
WEIGHTS = [(1 / 3, 1 / 18, 1 / 36)[sum(map(abs, v))] for v in C]
OPPOSITE = [C.index((-x, -y, -z)) for x, y, z in C]


def _add(a, b, s=1.0):
    return a[0] + s * b[0], a[1] + s * b[1], a[2] + s * b[2]


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(v):
    return sqrt(_dot(v, v))


def _sum(vectors):
    return tuple(map(fsum, zip(*vectors, strict=True)))


@dataclass
class Grain:
    p: tuple
    v: tuple
    r: float
    rho: float
    cluster: int

    def __post_init__(self):
        self.mass = 4 * pi / 3 * self.r**3 * self.rho
        self.force = ZERO

    def row(self, i):
        x, y, z = self.p
        vx, vy, vz = self.v
        return {
            "id": i,
            "cluster": self.cluster,
            "kind": "steel" if self.cluster < 0 else "ore",
            "x": x,
            "y": y,
            "z": z,
            "r": self.r,
            "vx": vx,
            "vy": vy,
            "vz": vz,
            "mass": self.mass,
        }


def _charge(seed):
    rng = Random(seed)
    grains, bonds = [], {}
    # Place the four constituents at the vertices of a regular tetrahedron.
    r = 0.045
    for group, centre in enumerate(
        product((-0.48, 0.0, 0.48), (-0.42, 0.2), (-0.22, 0.22))
    ):
        start = len(grains)
        v = (rng.uniform(-0.36, 0.36), -0.4, rng.uniform(-0.46, 0.46))
        for vertex in ((1, 1, 1), (-1, -1, 1), (1, -1, -1), (-1, 1, -1)):
            grains.append(Grain(_add(centre, vertex, r / sqrt(2)), v, r, 2900.0, group))
        for i, j in combinations(range(start, start + 4), 2):
            bonds[i, j] = 2 * r
    for x, z in product((-0.48, 0.0, 0.48), (-0.26, 0.26)):
        grains.append(Grain((x, 0.54, z), (0.0, -1.3, -0.3 * z), 0.073, 7800.0, -1))
    return grains, bonds


def _equilibrium(rho, u):
    base = 1 - 1.5 * _dot(u, u)
    return [
        w * rho * (base + a + 0.5 * a * a)
        for c, w in zip(C, WEIGHTS)
        for a in (3 * _dot(c, u),)
    ]


def _macro(f):
    rho = sum(f)
    x = y = z = 0.0
    for fi, (a, b, c) in zip(f, C):
        x += fi * a
        y += fi * b
        z += fi * c
    if not 0.90 <= rho <= 1.10:
        raise ArithmeticError("格点密度漂移超限")
    u = x / rho, y / rho, z / rho
    if not _norm(u) * sqrt(3) < 0.15:
        raise ArithmeticError("格点马赫数超出算例上限")
    return rho, u


class Carrier:
    """Stationary staircase wall. Local trilinear interpolation and its transpose."""

    def __init__(self, cells):
        self.dx = 2 / cells
        self.speed = self.dx * FLUID_HZ
        self.mass = RHO * self.dx**3
        self.shift = (cells / 2 - 0.5, cells / 2 - 0.5, cells / 4 - 0.5)
        self.index = {}
        self.xyz = []
        for i in product(range(cells), range(cells), range(cells // 2)):
            x, y, z = [(a - b) * self.dx for a, b in zip(i, self.shift)]
            if x * x + y * y < 1:
                self.index[i] = len(self.xyz)
                self.xyz.append((x, y, z))
        self.links = [
            [self.index.get((i + a, j + b, k + c)) for a, b, c in C]
            for i, j, k in self.index
        ]
        self.f = [WEIGHTS.copy() for _ in self.xyz]
        self.wall = ZERO
        self.peak_mach = 0.0
        self.exchange = 0.0
        self.max_density_error = 0.0

    def stencil(self, xyz):
        grid = [a / self.dx + b for a, b in zip(xyz, self.shift)]
        offsets = [
            [(floor(g), 1 - (g - floor(g))), (floor(g) + 1, g - floor(g))] for g in grid
        ]
        weights = []
        for (i, a), (j, b), (k, c) in product(*offsets):
            cell = self.index.get((i, j, k))
            if cell is not None and a * b * c > 0:
                weights.append((cell, a * b * c))
        total = fsum(w for _, w in weights)
        if not total:
            raise ArithmeticError("颗粒超出流体网格")
        return [(cell, w / total) for cell, w in weights]

    def couple(self, grain, rate):
        """Solve the isolated grain + stencil relaxation exactly over one LB tick."""
        cells = self.stencil(grain.p)
        mean = ZERO
        inverse = 1 / grain.mass
        local = []
        for cell, weight in cells:
            rho, u = _macro(self.f[cell])
            mean = _add(mean, u, weight * self.speed)
            inverse += weight**2 / (rho * self.mass)
            local.append((cell, weight, rho, u))
        # Relative velocity decays with the combined inverse mass. Apply the
        # opposite impulse by a difference of equilibria, not by changing rho.
        beta = -expm1(-rate * grain.mass * inverse / FLUID_HZ) / inverse
        impulse = _add(ZERO, _add(mean, grain.v, -1), beta)
        grain.v = _add(grain.v, impulse, 1 / grain.mass)
        self.exchange += _norm(impulse)
        for cell, w, rho, u in local:
            new_u = _add(u, impulse, -w / (rho * self.mass * self.speed))
            self.f[cell] = [
                fi + after - before
                for fi, after, before in zip(
                    self.f[cell], _equilibrium(rho, new_u), _equilibrium(rho, u)
                )
            ]

    def step(self):
        streamed = [[0.0] * 19 for _ in self.f]
        mx = my = mz = 0.0
        for i, (pop, links) in enumerate(zip(self.f, self.links)):
            rho, u = _macro(pop)
            self.peak_mach = max(self.peak_mach, _norm(u) * sqrt(3))
            self.max_density_error = max(self.max_density_error, abs(1 - rho))
            eq = _equilibrium(rho, u)
            for d, destination in enumerate(links):
                f = pop[d] + (eq[d] - pop[d]) / TAU
                if not f >= 0:
                    raise ArithmeticError("流体分布出现负值")
                if destination is None:
                    streamed[i][OPPOSITE[d]] = f
                    a, b, c = C[d]
                    mx -= 2 * a * f
                    my -= 2 * b * f
                    mz -= 2 * c * f
                else:
                    streamed[destination][d] = f
        self.wall = _add(self.wall, (mx, my, mz), self.mass * self.speed)
        self.f = streamed

    def sample(self):
        result = []
        for xyz, f in zip(self.xyz, self.f):
            rho, u = _macro(f)
            result.append([*xyz, *_add(ZERO, u, self.speed), rho * RHO])
        return result


def _contact(normal, overlap, relative, mass):
    """Linear contact, normal damping and a capped tangential slip force."""
    vn = _dot(normal, relative)
    fn = max(0.0, STIFFNESS * overlap - 0.46 * sqrt(STIFFNESS * mass) * vn)
    tangent = _add(relative, normal, -vn)
    slip = min(0.44 * fn / max(_norm(tangent), 1e-12), 0.4 * sqrt(STIFFNESS * mass))
    return _add(_add(ZERO, normal, fn), tangent, -slip)


def _dem(grains, bonds, strain, omega, dt, time, events):
    external = ZERO
    peak_overlap = 0.0
    for a in grains:
        x, y, z = a.p
        # Hydrostatic buoyancy is prescribed, not a resolved pressure force.
        a.force = (0.0, -9.81 * a.mass * (1 - RHO / a.rho), 0.0)
        wall_relative = _add(a.v, (-omega * y, omega * x, 0), -1)
        d = sqrt(x * x + y * y)
        wall = []
        if d + a.r > 1:
            wall.append(((-x / d, -y / d, 0), d + a.r - 1))
        if abs(z) + a.r > 0.5:
            wall.append(((0, 0, -1 if z > 0 else 1), abs(z) + a.r - 0.5))
        for normal, overlap in wall:
            a.force = _add(a.force, _contact(normal, overlap, wall_relative, a.mass))
            peak_overlap = max(peak_overlap, overlap)
        external = _add(external, a.force)
    for i, a in enumerate(grains):
        x, y, z = a.p
        for j in range(i + 1, len(grains)):
            b = grains[j]
            dx = x - b.p[0]
            if abs(dx) > 0.16:
                continue
            dy, dz = y - b.p[1], z - b.p[2]
            r = a.r + b.r
            dsq = dx * dx + dy * dy + dz * dz
            rest = bonds.get((i, j))
            if rest is None and dsq >= r * r:
                continue
            d = sqrt(dsq)
            if d < 1e-10:
                raise ArithmeticError("颗粒中心重合")
            n = (dx / d, dy / d, dz / d)
            v = _add(a.v, b.v, -1)
            m = a.mass * b.mass / (a.mass + b.mass)
            if rest is not None and d > rest * (1 + strain):
                events.append(
                    {
                        "t": time,
                        "pair": [i, j],
                        "elongation": d / rest - 1,
                        "released_j": 0.5 * STIFFNESS * (d - rest) ** 2,
                    }
                )
                del bonds[i, j]
                continue
            if rest is not None:
                force = _add(
                    ZERO,
                    n,
                    STIFFNESS * (rest - d) - 0.1 * sqrt(STIFFNESS * m) * _dot(n, v),
                )
            else:
                force = _contact(n, r - d, v, m)
            peak_overlap = max(peak_overlap, r - d)
            a.force = _add(a.force, force)
            b.force = _add(b.force, force, -1)
    if peak_overlap > 0.025:
        raise ArithmeticError("接触压缩超出原型范围")
    for a in grains:
        a.v = _add(a.v, a.force, dt / a.mass)
        if not _norm(a.v) * dt < 0.1 * a.r:
            raise ArithmeticError("离散元子步位移过大")
        a.p = _add(a.p, a.v, dt)
    return _add(ZERO, external, dt), peak_overlap


def simulate(
    *,
    frames=72,
    cells=10,
    substeps=20,
    seed=17,
    drag=3.0,
    strain=0.018,
    omega=2.25,
    capture=None,
):
    """Fixed 24 fps. Each output frame contains SI grain and fluid values."""
    for n, lo, hi in (
        (frames, 2, 288),
        (cells, 8, 14),
        (substeps, 20, 48),
        (seed, 0, 2**32 - 1),
    ):
        if type(n) is not int or not lo <= n <= hi:
            raise ValueError("非法网格、时长、子步或随机种子")
    if cells % 2:
        raise ValueError("网格直径须为偶数")
    for value, lo, hi in ((drag, 0, 8), (strain, 0.001, 0.2), (omega, -3, 3)):
        if (
            type(value) not in (int, float)
            or not lo <= value <= hi
            or not isfinite(value)
        ):
            raise ValueError("阻力、断键应变或转速超出原型范围")
    grains, bonds = _charge(seed)
    carrier = Carrier(cells)
    dt = 1 / (FLUID_HZ * substeps)
    initial = _sum(_add(ZERO, g.v, g.mass) for g in grains)
    external = ZERO
    events, rows = [], []
    peak_overlap = error = mass_error = 0.0
    initial_mass = len(carrier.f) * carrier.mass
    initial_bonds = len(bonds)
    tick = 0
    if capture is not None:
        capture(tick, tuple(g.p for g in grains))
    for k in range(frames):
        if k:
            for s in range(FLUID_HZ // FPS):
                for a in grains:
                    carrier.couple(a, drag)
                carrier.step()
                for i in range(substeps):
                    t = (k - 1) / FPS + s / FLUID_HZ + i * dt
                    impulse, overlap = _dem(grains, bonds, strain, omega, dt, t, events)
                    if capture is not None:
                        tick += 1
                        capture(tick, tuple(g.p for g in grains))
                    external = _add(external, impulse)
                    peak_overlap = max(peak_overlap, overlap)
        fluid = carrier.sample()
        fluid_p = _sum(_add(ZERO, r[3:6], r[6] * carrier.dx**3) for r in fluid)
        grain_p = _sum(_add(ZERO, g.v, g.mass) for g in grains)
        delta = _add(
            _add(fluid_p, grain_p), _add(_add(initial, external), carrier.wall), -1
        )
        error = max(error, _norm(delta))
        mass_error = max(
            mass_error,
            abs(fsum(r[6] for r in fluid) * carrier.dx**3 / initial_mass - 1),
        )
        if error > 1e-6 or mass_error > 1e-9:
            raise ArithmeticError("质量或动量收支不闭合")
        rows.append(
            {
                "t": k / FPS,
                "particles": [g.row(i) for i, g in enumerate(grains)],
                "bonds": [list(link) for link in bonds],
                "fluid": fluid,
            }
        )
    return {
        "schema": "frametrace.mill3d.v1",
        "calibrated": False,
        "fps": FPS,
        "radius": 1,
        "axial_length": 1,
        "omega": omega,
        "seed": seed,
        "drag": drag,
        "strain": strain,
        "step_hz": FLUID_HZ * substeps,
        "fluid_hz": FLUID_HZ,
        "dx": carrier.dx,
        "limits": [
            "synthetic",
            "full single phase",
            "fixed fluid walls",
            "point coupling",
            "soft bonded spheres",
            "no spin DOF",
            "not for production decisions",
        ],
        "events": events,
        "frames": rows,
        "stats": {
            "bonds_initial": initial_bonds,
            "bonds_remaining": len(bonds),
            "broken": len(events),
            "solid_mass_kg": fsum(a.mass for a in grains),
            "carrier_mass_kg": initial_mass,
            "max_fluid_mass_relative_error": mass_error,
            "max_balance_error_kg_m_s": error,
            "peak_mach": carrier.peak_mach,
            "peak_density_deviation": carrier.max_density_error,
            "max_overlap_m": peak_overlap,
            "sum_drag_impulse_norms_kg_m_s": carrier.exchange,
            "active_cells": len(carrier.f),
            "lattice_viscosity_m2_s": (TAU - 0.5) * carrier.dx**2 * FLUID_HZ / 3,
        },
    }
