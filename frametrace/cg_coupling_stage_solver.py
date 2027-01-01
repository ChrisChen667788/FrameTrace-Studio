"""Reciprocal point impulses for an optional rotating SPH restart.

The particles have numerical spin, not measured slurry microstructure.
The dispersion spring is a sensitivity control, never enabled by default.
"""

from math import fsum, log, sqrt

from . import cg_fluid as sph
from .cg_dynamics_next_motion import ZERO, add, cross, dot, mul, norm
from .cg_dynamics_next_wet import SpinWater
from .cg_field import require
from .cg_phase import immersed


def matvec(matrix, v):
    return tuple(dot(row, v) for row in matrix)


def solve(matrix, b):
    """Symmetric positive definite 3x3 Cholesky without a matrix inverse."""
    (a, x, y), (u, d, z), (v, w, f) = matrix
    require((x, y, z) == (u, v, w) and a > 0, "Invalid mobility")
    l = sqrt(a)
    p, q = x / l, y / l
    require(d > p * p, "Singular mobility")
    r = sqrt(d - p * p)
    t = (z - p * q) / r
    require(f > q * q + t * t, "Indefinite mobility")
    s = sqrt(f - q * q - t * t)
    i = b[0] / l
    j = (b[1] - p * i) / r
    k = (b[2] - q * i - t * j) / s
    z = k / s
    y = (j - t * z) / r
    return (i - p * y - q * z) / l, y, z


def stencil(g, water, weights):
    """Interpolate point speed and the inverse effective mass tensor together."""
    relative = mul(-1, g.v)
    a = d = f = 1 / g.mass
    b = c = e = 0.0
    arms = []
    inertia = water.inertia
    for i, w in weights:
        arm = add(g.p, water.p[i], -1)
        arms.append((i, w, arm))
        relative = add(relative, add(water.v[i], cross(water.spin[i], arm)), w)
        x, y, z = arm
        s = w * w / inertia
        m = w * w / water.mass
        a += m + s * (y * y + z * z)
        d += m + s * (x * x + z * z)
        f += m + s * (x * x + y * y)
        b -= s * x * y
        c -= s * x * z
        e -= s * y * z
    return arms, relative, ((a, b, c), (b, d, e), (c, e, f))


def drag_step(k, u, alpha, lift):
    require(alpha >= 0 and lift >= 0, "Negative transfer strength")
    a = tuple(
        tuple(float(i == j) + alpha * k[i][j] for j in range(3)) for i in range(3)
    )
    impulse = solve(a, mul(alpha, u))
    after = add(u, matvec(k, impulse), -1)
    heat = 0.5 * dot(impulse, add(u, after))
    require(heat >= -1e-12, "Active drag")
    buoyant = lift * (0.5 * lift * k[1][1] - after[1])
    return impulse, heat, buoyant


def scatter(water, g, arms, impulse):
    g.v = add(g.v, impulse, 1 / g.mass)
    inertia = water.inertia
    for i, w, arm in arms:
        water.v[i] = add(water.v[i], impulse, -w / water.mass)
        water.spin[i] = add(water.spin[i], cross(arm, impulse), -w / inertia)


def shear(water, i, j, d, beta):
    """A common midpoint and an implicit normal + tangent shear solve."""
    m = water.mass
    inertia = water.inertia
    arm = mul(0.5, add(water.p[j], water.p[i], -1))
    spin = water.spin
    v = water.v
    u = add(add(v[i], v[j], -1), cross(add(spin[i], spin[j]), arm))
    parallel = mul(4 * dot(arm, u) / (d * d), arm)
    normal = 1 + 2 * beta
    tangent = normal + 0.5 * beta * d * d * m / inertia
    J = mul(-m * beta, add(mul(1 / tangent, u), parallel, 1 / normal - 1 / tangent))
    torque = cross(arm, J)
    heat = -dot(J, u) - dot(J, J) / m - dot(torque, torque) / inertia
    v[i], v[j] = add(v[i], J, 1 / m), add(v[j], J, -1 / m)
    spin[i], spin[j] = (
        add(spin[i], torque, 1 / inertia),
        add(spin[j], torque, 1 / inertia),
    )
    return heat


def compression(water):
    return (
        water.mass
        * sph.SOUND**2
        * fsum(log(r / sph.RHO) + sph.RHO / r - 1 for r in water.rho if r > sph.RHO)
    )


def crowding(pairs, h):
    return [(min(i, j), max(i, j)) for i, j, d, _ in pairs if d < 0.1 * h]


def spring(d, h, stiffness):
    overlap = max(0, 0.32 * h - d)
    return stiffness * overlap, 0.5 * stiffness * overlap * overlap


class Reciprocal(SpinWater):
    stiffness = 0.0
    centered = False

    def __init__(self, case, friction, shells):
        require(shells in (1, 2), "Volume stencil required")
        super().__init__(case, friction, shells)
        self.initial = None
        self.work.update(
            dict.fromkeys(
                (
                    "buoyancy_j",
                    "shear_heat_j",
                    "compression_change_j",
                    "spring_change_j",
                    "gravity_j",
                    "max_spin_rate",
                    "peak_shear_balance_j",
                    "peak_kick_residual_j",
                    "abs_kick_residual_j",
                    "abs_exchange_nms",
                    "abs_shear_nms",
                ),
                0.0,
            )
        )

    def couple(self, g):
        if self.initial is None:
            self.initial = (
                self.energy(),
                self.angular(),
                self.work["solid_exchange_nms"],
            )
        wet, weights = immersed(self, g, self.shells)
        if not wet:
            return ZERO
        arms, u, k = stencil(g, self, weights)
        displaced = wet * g.mass / g.rho * self.dt
        lift = displaced * sph.RHO * sph.G if self.volume_lift else 0.0
        drag, heat, work = drag_step(
            k, u, self.case.drag * g.mass * wet * self.dt, lift
        )
        impulse = add(drag, (0.0, lift, 0.0))
        before = g.v
        scatter(self, g, arms, impulse)
        self.work["solid_exchange_j"] += 0.5 * dot(add(before, g.v), impulse)
        self.work["solid_exchange_nms"] += cross(g.p, impulse)[2]
        self.work["buoyancy_j"] += work
        self.exchange += norm(drag)
        self.lift += lift
        self.dissipated += heat
        self.volume_seconds += displaced
        return impulse

    def pool_forces(self):
        """Central pressure only. Shear already applied by midpoint exchange."""
        a = [[0.0, -sph.G, 0.0] for _ in self.p]
        P = [sph.SOUND**2 * max(0.0, r - sph.RHO) / (r * r) for r in self.rho]
        for i, j, d, w in self.pairs:
            strength = self.mass * w * (P[i] + P[j])
            if self.stiffness:
                strength += spring(d, self.dx, self.stiffness)[0]
            f = mul(strength / d, add(self.p[i], self.p[j], -1))
            a[i] = add(a[i], f)
            a[j] = add(a[j], f, -1)
        return a

    def forces(self):
        a = self.pool_forces()
        return [mul(0.5, x) for x in a] if self.centered else a

    def second_kick(self, old):
        # Parent computes angular attribution assuming the full gravity kick at entry.
        # Replace that attribution by equal half-kicks at the two endpoint positions.
        factor = 0.5 * self.dt * self.mass * sph.G
        self.work["viscous_torque_nms"] -= factor * fsum(p[0] for p in old)
        self.work["gravity_torque_nms"] += factor * fsum(
            p[0] - q[0] for p, q in zip(old, self.p, strict=True)
        )
        for i, a in enumerate(self.pool_forces()):
            v = self.v[i]
            new = add(v, a, 0.5 * self.dt)
            self.work["kick_j"] += 0.25 * self.mass * self.dt * dot(add(v, new), a)
            self.v[i] = new
            self.peak_speed = max(self.peak_speed, norm(new))
        self.peak_cfl = (sph.SOUND + self.peak_speed) * self.dt / self.dx
        require(self.peak_cfl < sph.CFL_LIMIT, "CFL after pressure correction")
        self.moments[-1]["angular"] = self.angular()

    def potential(self):
        if not self.stiffness:
            return 0.0
        return self.mass * fsum(
            spring(d, self.dx, self.stiffness)[1] for _, _, d, _ in self.pairs
        )

    def advance(self):
        w = self.work
        e = self.energy()
        L = self.angular()
        if self.initial is not None:
            old, angular, solid = self.initial
            change = L - angular
            err = change + (w["solid_exchange_nms"] - solid)
            w["fluid_exchange_nms"] += change
            w["exchange_defect_nms"] += err
            w["abs_exchange_nms"] += abs(err)
            w["exchange_j"] += e - old
            self.initial = None
        heat = 0.0
        scale = 4 * sph.VISC * self.mass * self.dt
        for i, j, d, grad in self.pairs:
            beta = (
                scale
                * grad
                * d
                / ((self.rho[i] + self.rho[j]) * (d * d + 0.01 * self.dx**2))
            )
            heat += shear(self, i, j, d, beta)
        require(heat >= -1e-10, "Active shear")
        w["shear_heat_j"] += heat
        loss = self.energy() - e
        w["peak_shear_balance_j"] = max(w["peak_shear_balance_j"], abs(loss + heat))
        w["kick_j"] += loss
        torque = self.angular() - L
        w["viscous_torque_nms"] += torque
        w["abs_shear_nms"] += abs(torque)
        old = self.p.copy()
        before = w["kick_j"]
        U = compression(self)
        V = self.potential()
        super().advance()
        if self.centered:
            self.second_kick(old)
        gravity = (
            self.mass
            * sph.G
            * fsum(p[1] - q[1] for p, q in zip(old, self.p, strict=True))
        )
        dU = compression(self) - U
        dV = self.potential() - V
        residual = w["kick_j"] - before - gravity + dU + dV
        w["gravity_j"] += gravity
        w["compression_change_j"] += dU
        w["spring_change_j"] += dV
        w["peak_kick_residual_j"] = max(w["peak_kick_residual_j"], abs(residual))
        w["abs_kick_residual_j"] += abs(residual)
        w["max_spin_rate"] = max(w["max_spin_rate"], max(map(norm, self.spin)))
        self.moments[-1].update(
            pairs=crowding(self.pairs, self.dx),
            residual_j=residual,
            compression_j=U + dU,
            spring_j=V + dV,
        )


class Centered(Reciprocal):
    centered = True


def supported(p, v, a, rad):
    """Project outward acceleration only on an already load-bearing contact."""
    x, y, z = p
    radius = sqrt(x * x + y * y)
    normals = []
    if radius >= 1 - rad - 1e-11:
        normals.append((x / radius, y / radius, 0.0))
    if abs(z) >= 0.5 - rad - 1e-11:
        normals.append((0.0, 0.0, 1.0 if z > 0 else -1.0))
    reaction = ZERO
    for n in normals:
        if abs(dot(v, n)) < 1e-10 and dot(a, n) > 0:
            reaction = add(reaction, n, -dot(a, n))
    return reaction


class Constrained(Centered):
    def __init__(self, *args):
        super().__init__(*args)
        self.work.update(load_support_ns=0.0, load_support_j=0.0)

    def pool_forces(self):
        a = super().pool_forces()
        for i, p in enumerate(self.p):
            r = supported(p, self.v[i], a[i], self.dx / 2)
            if r == ZERO:
                continue
            impulse = mul(0.5 * self.mass * self.dt, r)
            self.wall = add(self.wall, impulse)
            self.work["load_support_ns"] += norm(impulse)
            a[i] = add(a[i], r)
            self.work["load_support_j"] += dot(
                impulse, add(self.v[i], a[i], 0.25 * self.dt)
            )
        return a


class Dispersed(Constrained):
    stiffness = 1200.0
