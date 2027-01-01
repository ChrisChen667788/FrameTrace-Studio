"""Optional wet-mill sensitivity experiments. No film solver changes, SI units."""

from dataclasses import replace
from functools import lru_cache
from itertools import product
from math import dist, fsum, hypot, isclose, pi, sqrt
from statistics import fmean

from . import cg_fluid as sph
from .cg_field import require
from .cg_fluid_audit import audit, config
from .cg_refine import digest
from .mill_3d import ZERO, _add, _charge, _dot, _norm, _sum

FRICTION = 0.08  # Deliberate sensitivity perturbation, never an equipment fit.


@lru_cache(maxsize=2)
def quadrature(shells):
    """14 angular samples per equal-volume shell, preserving mean square radius."""
    require(type(shells) is int and shells in (1, 2), "Unsupported radial rule")
    nodes = []
    for band in range(shells):
        a, b = (band / shells) ** (1 / 3), ((band + 1) / shells) ** (1 / 3)
        r = sqrt(0.6 * (b**5 - a**5) / (b**3 - a**3))
        for axis in range(3):
            for sign in (-1, 1):
                nodes.append(
                    (
                        tuple(sign * r if k == axis else 0.0 for k in range(3)),
                        1 / (15 * shells),
                    )
                )
        for signs in product((-1, 1), repeat=3):
            nodes.append((tuple(s * r / sqrt(3) for s in signs), 3 / (40 * shells)))
    return tuple(nodes)


def immersed(liquid, grain, shells):
    """Sphere-average clipped SPH liquid occupancy and transpose impulse weights."""
    h = liquid.dx
    candidates = [
        (i, p) for i, p in enumerate(liquid.p) if dist(p, grain.p) < 2 * h + grain.r
    ]
    if not candidates:
        return 0.0, []
    scale = liquid.mass / (sph.RHO * pi * h**3)
    acc = [0.0] * len(candidates)
    for node, volume in quadrature(shells):
        pos = _add(grain.p, node, grain.r)
        weights = [sph.kernel(dist(p, pos) / h) * scale for i, p in candidates]
        factor = volume / max(1.0, fsum(weights))
        for j, w in enumerate(weights):
            acc[j] += w * factor
    wet = fsum(acc)
    if not wet:
        return 0.0, []
    return min(1.0, wet), [
        (i, w / wet) for (i, _), w in zip(candidates, acc, strict=True) if w
    ]


class PhaseLiquid(sph.Liquid):
    """A/B controls for rotating frictional contact and volume-averaged buoyancy."""

    def __init__(self, case, friction=0.0, shells=0):
        require(
            type(friction) in (int, float) and 0 <= friction <= 1, "Invalid friction"
        )
        require(type(shells) is int and shells in (0, 1, 2), "Invalid quadrature")
        self.mu = friction
        self.shells = shells
        self.motor_work = self.slip_loss = self.slip_impulse = 0.0
        self.peak_balance = self.exchange_error = 0.0
        self.touch_count = 0
        self.volume_seconds = 0.0
        self.volume_lift = bool(shells and case.buoyancy)
        # Keep original centre-based drag and suppress only centre-based lift.
        super().__init__(replace(case, buoyancy=False) if self.volume_lift else case)

    def bound(self, pos, v):
        p, free = super().bound(pos, v)
        if not self.mu:
            return p, free
        x, y, z = pos
        r = hypot(x, y)
        limit = 1 - 0.5 * self.dx
        radial = r > limit
        cap = abs(z) > 0.5 - 0.5 * self.dx
        if not (radial or cap):
            return p, free
        # At a rim only the circumferential tangent is common to both surfaces.
        # Use actual liner radius for its prescribed tangential speed.
        if radial:
            tangent = (-y / r, x / r, 0.0)
            wall = _add(ZERO, tangent, self.case.omega)
            circumferential = self.case.omega - _dot(tangent, free)
            dv = _add((0.0, 0.0, 0.0 if cap else -free[2]), tangent, circumferential)
        else:
            wall = (-self.case.omega * y, self.case.omega * x, 0.0)
            dv = (wall[0] - free[0], wall[1] - free[1], 0.0)
        speed = _norm(dv)
        normal = dist(v, free)
        if not speed or not normal:
            return p, free
        change = min(speed, self.mu * normal)
        delta = _add(ZERO, dv, change / speed)
        after = _add(free, delta)
        power = self.mass * _dot(wall, delta)
        slip = self.mass * change * (speed - 0.5 * change)
        gain = 0.5 * self.mass * (_dot(after, after) - _dot(free, free))
        self.peak_balance = max(self.peak_balance, abs(gain + slip - power))
        self.motor_work += power
        self.slip_loss += slip
        self.slip_impulse += self.mass * change
        self.touch_count += 1
        return p, after

    def couple(self, g):
        impulse = super().couple(g)
        if not self.volume_lift:
            return impulse
        wet, weights = immersed(self, g, self.shells)
        if not wet:
            return impulse
        displacement = wet * (g.mass / g.rho)
        self.volume_seconds += displacement * self.dt
        lift = displacement * sph.RHO * sph.G * self.dt
        g.v = _add(g.v, (0.0, lift / g.mass, 0.0))
        for i, w in weights:
            self.v[i] = _add(self.v[i], (0.0, -lift * w / self.mass, 0.0))
        self.exchange_error = max(
            self.exchange_error, abs(lift - fsum(lift * w for _, w in weights))
        )
        self.lift += lift
        return _add(impulse, (0.0, lift, 0.0))


def experiment(reference, friction=0.0, shells=0):
    audit(reference)
    case = config(reference)
    require(case.buoyancy, "Baseline must have buoyancy enabled")
    liquid = PhaseLiquid(case, friction, shells)
    grains, bonds = _charge(case.seed)

    def momentum():
        return _add(liquid.momentum(), _sum(_add(ZERO, g.v, g.mass) for g in grains))

    initial = momentum()
    tick = 0
    ext = ZERO
    rows = []
    events = []
    peak = 0
    for i, original in enumerate(reference["frames"]):
        if i:
            tick, ext, overlap = sph.integrate(
                case, liquid, grains, bonds, tick, ext, events
            )
            peak = max(peak, overlap)
        error = dist(momentum(), _add(initial, _add(ext, liquid.wall)))
        require(
            error < 1e-6 and len(bonds) + len(events) == 72,
            "Momentum or fracture drift",
        )
        xyz = [
            dist(g.p, tuple(p[k] for k in "xyz"))
            for g, p in zip(grains, original["particles"], strict=True)
        ]
        water = [
            dist(p, s[:3]) for p, s in zip(liquid.p, original["fluid"], strict=True)
        ]
        rows.append(
            {
                "t": i / sph.FPS,
                "momentum_error_ns": error,
                "liquid_rms_mm": 1000 * sqrt(fmean(x * x for x in water)),
                "solid_rms_mm": 1000 * sqrt(fmean(x * x for x in xyz)),
                "lift_ns": liquid.lift,
                "tangential_work_j": liquid.motor_work,
                "slip_loss_j": liquid.slip_loss,
                "cumulative_wet_volume_m3_s": liquid.volume_seconds if shells else None,
                "broken": len(events),
                "fluid_digest": digest(liquid.state()),
                "solid_digest": digest([g.row(k) for k, g in enumerate(grains)]),
            }
        )
        if not shells and not friction:
            require(
                liquid.state() == original["fluid"]
                and rows[-1]["solid_digest"] == digest(original["particles"]),
                "Unperturbed experiment differs from original states",
            )
    if shells:
        require(
            isclose(
                liquid.lift, sph.RHO * sph.G * liquid.volume_seconds, rel_tol=1e-11
            ),
            "Invalid displacement balance",
        )
    require(
        liquid.peak_balance < 1e-8 and liquid.exchange_error < 1e-10,
        "Wall or reciprocal lift mismatch",
    )
    return {
        "schema": "frametrace.cg.phase.1",
        "source_digest": digest(reference),
        "friction": friction,
        "shells": shells,
        "frames": rows,
        "peak_overlap_m": peak,
        "max_momentum_error_ns": max(r["momentum_error_ns"] for r in rows),
        "max_contact_identity_error_j": liquid.peak_balance,
        "max_lift_error_ns": liquid.exchange_error,
        "tangential_contacts": liquid.touch_count,
        "absolute_slip_impulse_ns": liquid.slip_impulse,
        "peak_cfl": liquid.peak_cfl,
        "peak_density_ratio": liquid.peak_ratio,
        "changed_bonds": len(
            {tuple(e["pair"]) for e in events}
            ^ {tuple(e["pair"]) for e in reference["events"]}
        ),
        "calibrated": False,
        "signed_off": False,
        "simulation_updates": [],
    }
