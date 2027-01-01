"""Continuous short-window mill replay with finite-radius rotating liquid parcels.

The per-contact work identity is not an energy-conservation certificate for the
coupled system. Keep numerical torque and exchange work visible.
"""

from math import dist, fsum

from . import cg_fluid as sph
from .cg_dynamics_next_motion import ZERO, Ball, add, cross, dot, drift, mul, norm
from .cg_field import require
from .cg_fluid_audit import config, restore
from .cg_phase import FRICTION, PhaseLiquid
from .cg_refine import digest


class StudyCase(sph.Case):
    _rates = (480, 960, 1920)


def orbital(points, vel, mass):
    return fsum(mass * cross(p, v)[2] for p, v in zip(points, vel, strict=True))


def translational(vel, mass):
    return 0.5 * mass * fsum(dot(v, v) for v in vel)


class SpinWater(PhaseLiquid):
    def __init__(self, case, friction, shells):
        super().__init__(case, friction, shells)
        self.spin = [ZERO] * len(self.p)
        self.counters = {"barrel": 0, "rim": 0, "cap": 0}
        self.work = {
            k: 0.0
            for k in (
                "wall_j",
                "normal_j",
                "slip_j",
                "exchange_j",
                "solid_exchange_j",
                "kick_j",
                "wall_torque_nms",
                "exchange_defect_nms",
                "viscous_torque_nms",
                "gravity_torque_nms",
                "orbital_only_deficit_nms",
                "support_norm_ns",
                "fluid_exchange_nms",
                "solid_exchange_nms",
            )
        }
        self.moments = []
        self.first = None
        self.peak_angle_error = self.peak_energy_error = 0.0

    @property
    def inertia(self):
        return 0.4 * self.mass * (self.dx / 2) ** 2

    def spin_energy(self):
        return 0.5 * self.inertia * fsum(dot(w, w) for w in self.spin)

    def energy(self):
        return translational(self.v, self.mass) + self.spin_energy()

    def angular(self):
        return orbital(self.p, self.v, self.mass) + self.inertia * fsum(
            w[2] for w in self.spin
        )

    def couple(self, g):
        if self.first is None:
            self.first = (
                translational(self.v, self.mass),
                orbital(self.p, self.v, self.mass),
            )
        before = g.v
        impulse = super().couple(g)
        self.work["solid_exchange_j"] += 0.5 * dot(add(before, g.v), impulse)
        self.work["exchange_defect_nms"] += cross(g.p, impulse)[2]
        self.work["solid_exchange_nms"] += cross(g.p, impulse)[2]
        return impulse

    def advance(self):
        m, dt = self.mass, self.dt
        if self.first:
            self.work["exchange_j"] += translational(self.v, m) - self.first[0]
            change = orbital(self.p, self.v, m) - self.first[1]
            self.work["exchange_defect_nms"] += change
            self.work["fluid_exchange_nms"] += change
            self.first = None
        forces = self.forces()
        sample_time = len(self.moments) * dt
        for i, (p, v, a) in enumerate(zip(self.p, self.v, forces, strict=True)):
            incoming = add(v, a, dt)
            self.peak_speed = max(self.peak_speed, norm(incoming))
            self.peak_cfl = (sph.SOUND + self.peak_speed) * dt / self.dx
            require(self.peak_cfl < sph.CFL_LIMIT, "CFL limit")
            self.work["kick_j"] += 0.5 * m * dot(add(v, incoming), mul(dt, a))
            self.work["gravity_torque_nms"] -= p[0] * sph.G * m * dt
            self.work["viscous_torque_nms"] += (
                cross(p, add(a, (0, sph.G, 0)))[2] * m * dt
            )
            ball = Ball(p, incoming, self.dx / 2, m, self.spin[i])
            final, events, support = drift(ball, dt, self.case.omega, self.mu)
            self.wall = add(self.wall, add(final.v, incoming, -1), m)
            self.work["support_norm_ns"] += norm(support)
            for item in events:
                self.counters[item["region"]] += 1
                self.work["wall_j"] += item["wall_work"]
                self.work["normal_j"] += item["normal_loss"]
                self.work["slip_j"] += item["slip_loss"]
                self.work["wall_torque_nms"] += item["angular"][2]
                self.work["orbital_only_deficit_nms"] += item["missing_without_spin"][2]
                self.peak_angle_error = max(
                    self.peak_angle_error, item["angular_error"]
                )
                self.peak_energy_error = max(
                    self.peak_energy_error, abs(item["energy_error"])
                )
            self.p[i], self.v[i], self.spin[i] = final.p, final.v, final.spin
        self.rebuild()
        self.moments.append(
            {
                "t_rel": sample_time + dt,
                "angular": self.angular(),
                "spin_j": self.spin_energy(),
                "contacts": sum(self.counters.values()),
                "max_density_ratio": max(self.rho) / sph.RHO,
                "min_spacing_h": min(r for _, _, r, _ in self.pairs) / self.dx,
            }
        )


def restore_trial(raw, start, rate, friction, shells, *, water_factory=SpinWater):
    base = config(raw)
    require(type(start) is int and 0 <= start < base.frames - 1, "Invalid restart time")
    require(
        type(rate) is int and rate in StudyCase._rates and base.dem_hz % rate == 0,
        "Incompatible step clocks",
    )
    case = StudyCase(**(vars(base) | {"fluid_hz": rate}))
    grains, bonds, old = restore(base, raw["frames"][start])
    water = water_factory(case, friction, shells)
    water.p = old.p.copy()
    water.v = old.v.copy()
    water.rebuild()
    require(water.state() == raw["frames"][start]["fluid"], "Inconsistent restart")
    return water, grains, bonds, case


def trial(raw, start, count, rate, mu=FRICTION, shells=1, *, water_factory=SpinWater):
    water, grains, bonds, case = restore_trial(
        raw, start, rate, mu, shells, water_factory=water_factory
    )
    require(
        type(count) is int and 1 <= count <= case.frames - start - 1,
        "Outside source window",
    )
    tick = start * (case.dem_hz // sph.FPS)
    e0 = water.energy()
    l0 = water.angular()

    def total():
        return add(water.momentum(), sph._sum(mul(g.mass, g.v) for g in grains))

    p0 = total()
    snapshots = []
    frames = raw["frames"]
    events = []
    ext = ZERO
    max_overlap = 0
    for i in range(start + 1, start + count + 1):
        tick, ext, overlap = sph.integrate(
            case, water, grains, bonds, tick, ext, events
        )
        max_overlap = max(max_overlap, overlap)
        mismatch = dist(total(), add(add(p0, ext), water.wall))
        require(mismatch < 1e-6, "Linear impulse balance failed")
        work = water.work
        net = work["wall_j"] - work["normal_j"] - work["slip_j"]
        error = water.energy() - e0 - (work["exchange_j"] + work["kick_j"] + net)
        require(abs(error) < 1e-6, "Water energy attribution failed")
        expected = work["wall_torque_nms"] + work["gravity_torque_nms"]
        angular_gap = water.angular() - l0 - expected
        angle_error = (
            angular_gap - work["fluid_exchange_nms"] - work["viscous_torque_nms"]
        )
        require(abs(angle_error) < 1e-6, "Water angular impulse attribution failed")
        free_surface = [y for line in sph.surface(water) for y in line]
        reference = frames[i]
        snapshots.append(
            {
                "t": i / sph.FPS,
                "momentum_error_ns": mismatch,
                "energy_error_j": error,
                "angular_error_nms": angle_error,
                "spin_energy_j": water.spin_energy(),
                "delta_water_l_minus_wall_gravity_nms": angular_gap,
                "xyz": [list(g.p) for g in grains],
                "spin_digest": digest(water.spin),
                "liquid_digest": digest(water.state()),
                "surface": free_surface,
                "max_shift_m": max(
                    dist(g.p, [p[k] for k in "xyz"])
                    for g, p in zip(grains, reference["particles"], strict=True)
                ),
            }
        )
    return {
        "controls": {
            "start": start,
            "count": count,
            "rate": case.fluid_hz,
            "mu": mu,
            "shells": shells,
            "dem_hz": case.dem_hz,
            "seed": case.seed,
        },
        "zero_initial_spin": True,
        "work": water.work,
        "contacts": water.counters,
        "peak_cfl": water.peak_cfl,
        "peak_ratio": water.peak_ratio,
        "peak_energy_error_j": water.peak_energy_error,
        "peak_angle_error_nms": water.peak_angle_error,
        "peak_overlap_m": max_overlap,
        "lift_ns": water.lift,
        "dissipated_drag_j": water.dissipated,
        "volume_time_m3s": water.volume_seconds,
        "events": events,
        "series": water.moments,
        "samples": snapshots,
        "source": digest(raw),
        "signed_off": False,
        "calibrated": False,
    }
