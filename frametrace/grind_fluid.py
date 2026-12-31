"""An illustrative free surface in the lower half of a 1 m radius mill (SI).

Finite volumes for 1-D Saint-Venant flow in x, y up, per metre of axial width.
Hydrostatic reconstruction follows Audusse et al. (2004), §2, with a local
Lax-Friedrichs flux. https://doi.org/10.1137/S1064827503431090

The liquid starts at rest, then exchanges momentum with prescribed moving
disks. The bulk and normal drag coefficients are illustrative. Disks do not
exclude fluid volume, feel buoyancy or receive a reaction force. There is no
vertical momentum equation, free spray, rheology, or 3-D turbulence model.
"""

from math import exp, fsum, isfinite, sqrt

_G = 9.81
_CFL = 0.38
_DRAG = 4.0  # particle relaxation rate at unit immersed coverage, 1/s
_LOSS = 1.1  # aggregate linear resistance, 1/s
_RHO = 1200.0  # illustrative homogeneous suspension, kg/m^3
_DRY = 1e-9  # zero momentum in a thin film, but never delete its water


def _number(value, low, high):
    return type(value) in (int, float) and low <= value <= high and isfinite(value)


def _disks(row):
    if not isinstance(row, list) or len(row) > 4096:
        raise ValueError("颗粒帧须是至多 4096 个对象的列表")
    disks = {}
    for p in row:
        if not isinstance(p, dict) or type(p.get("id")) is not int or p["id"] in disks:
            raise ValueError("每帧颗粒需要唯一整数 ID")
        if not (
            _number(p.get("x"), -1, 1)
            and _number(p.get("y"), -1, 1)
            and _number(p.get("r"), 1e-6, 0.5)
            and _number(p.get("vx"), -30, 30)
            and _number(p.get("vy"), -30, 30)
            and p["x"] ** 2 + p["y"] ** 2 <= 1.000001
        ):
            raise ValueError("颗粒位置、半径或速度超出示例范围")
        disks[p["id"]] = p["x"], p["y"], p["vx"], p["vy"], p["r"]
    return disks


def _transport(h, u, bed, dt_dx):
    """One conservative update. Reflecting walls, a shared flux on each face."""
    next_h = h.copy()
    momentum = [d * v for d, v in zip(h, u)]
    n = len(h)
    for i in range(n + 1):
        left, right = max(0, i - 1), min(i, n - 1)
        z = max(bed[left], bed[right])
        a = max(0.0, h[left] + bed[left] - z)
        b = max(0.0, h[right] + bed[right] - z)
        if not a and not b:
            continue
        v = -u[left] if not i else u[left]
        w = -u[right] if i == n else u[right]
        speed = max(abs(v) + sqrt(_G * a), abs(w) + sqrt(_G * b))
        flux_h = 0.5 * (a * v + b * w - speed * (b - a))
        flux_q = 0.5 * (a * v * v + b * w * w - speed * (b * w - a * v))
        # Subtract the left/right hydrostatic pressures on their own sides.
        # Their residual vanishes at rest even across an emerging shoreline.
        pressure = 0.25 * _G * (b * b - a * a)
        if i:
            next_h[left] -= dt_dx * flux_h
            momentum[left] -= dt_dx * (flux_q + pressure)
        if i < n:
            next_h[right] += dt_dx * flux_h
            momentum[right] += dt_dx * (flux_q - pressure)
    return next_h, momentum


def _drag(x, bed, h, momentum, pairs, t, dt, dx):
    """Integrate du/dt = drive - resistance*u exactly for frozen local drag."""
    drive = [0.0] * len(x)
    resistance = [_LOSS] * len(x)
    for (x0, y0, vx0, vy0, r), (x1, y1, vx1, vy1, _) in pairs:
        cx, cy = x0 + t * (x1 - x0), y0 + t * (y1 - y0)
        vx, vy = vx0 + t * (vx1 - vx0), vy0 + t * (vy1 - vy0)
        if cy - r > 0:
            continue
        start = max(0, int((cx - r + 1) / dx))
        stop = min(len(x), 1 + int((cx + r + 1) / dx))
        for i in range(start, stop):
            nx = (x[i] - cx) / r
            if h[i] <= _DRY or abs(nx) >= 1:
                continue
            ny = sqrt(1 - nx * nx)
            bottom, top = max(bed[i], cy - r * ny), min(bed[i] + h[i], cy + r * ny)
            if bottom >= top:
                continue
            # Wetted chord weights the isotropic term and normal projection
            # n_x * (n dot relative_velocity). Opposite vertical components
            # cancel when submerged. On entry they push away from the centre.
            lower = max(0.0, min(top, cy) - bottom)
            upper = top - bottom - lower
            scale = _DRAG / h[i]
            k = scale * (top - bottom) * (1 + nx * nx)
            resistance[i] += k
            drive[i] += k * vx + scale * (upper - lower) * nx * ny * vy
    u = []
    for d, q, a, b in zip(h, momentum, drive, resistance):
        if d < 0 or not isfinite(d) or not isfinite(q):
            raise ArithmeticError("液深或动量无效")
        decay = exp(-dt * b)
        u.append(q / d * decay + a / b * (1 - decay) if d > _DRY else 0.0)
    return u


def solve(particles, fps=None, *, cells=128, level=-0.39):
    """Return JSON-ready cell centres, elevations and fluid states at DEM times.

    surface is absolute y in metres. Only draw wet cells (surface > bed).
    velocity is depth-averaged x speed in m/s. Momentum and mechanical
    energy are per metre of width, referenced to y = -1 m.
    """
    if not isinstance(particles, dict) or not isinstance(particles.get("frames"), list):
        raise TypeError("需要颗粒仿真输出")
    if not _number(particles.get("radius", 1), 1, 1):
        raise ValueError("浅水算例只处理半径 1 m 的滚筒")
    rows = particles["frames"]
    fps = particles.get("fps", 24) if fps is None else fps
    if not _number(fps, 1, 240) or particles.get("fps", fps) != fps:
        raise ValueError("帧率无效或与颗粒帧率不符")
    if (
        type(cells) is not int
        or not 16 <= cells <= 512
        or not _number(level, -0.95, -0.1)
    ):
        raise ValueError("需要 16–512 个网格，初始水位须在 −0.95 至 −0.1 m")
    if not rows:
        raise ValueError("至少需要一帧颗粒")
    dx = 2 / cells
    x = [-1 + (i + 0.5) * dx for i in range(cells)]
    bed = [-sqrt(1 - xi * xi) for xi in x]
    h = [max(0.0, level - z) for z in bed]
    u = [0.0] * cells
    area = fsum(h) * dx
    steps = 0
    drift = peak_courant = peak_speed = max_excursion = 0.0
    frames = []
    previous = {}
    for row in rows:
        current = _disks(row)
        if frames:
            # A parent persists up to the fracture frame. New fragments
            # enter the forcing field from their first recorded position.
            pairs = [(a, current.get(pid, a)) for pid, a in sorted(previous.items())]
            elapsed = 0.0
            while elapsed < 1 / fps:
                speed = max(abs(v) + sqrt(_G * d) for v, d in zip(u, h))
                dt = min(_CFL * dx / speed, 1 / fps - elapsed)
                if not isfinite(dt) or dt <= 0 or speed > 100:
                    raise ArithmeticError("浅水状态超出教学范围，拒绝推进")
                h, q = _transport(h, u, bed, dt / dx)
                u = _drag(x, bed, h, q, pairs, (elapsed + dt / 2) * fps, dt, dx)
                elapsed += dt
                steps += 1
                peak_courant = max(peak_courant, dt * speed / dx)
                peak_speed = max(peak_speed, max(map(abs, u)))
                drift = max(drift, abs(fsum(h) * dx - area) / area)
                if drift > 1e-9 or any(d + z > 0 for d, z in zip(h, bed)):
                    raise ArithmeticError("质量偏差过大或液面超出滚筒下半截面")
        previous = current
        surface = [d + z for d, z in zip(h, bed)]
        max_excursion = max(
            max_excursion, max(abs(y - level) for y, d in zip(surface, h) if d > _DRY)
        )
        frames.append(
            {
                "surface": surface,
                "velocity": u,
                "area_m2": fsum(h) * dx,
                "momentum_per_m": _RHO * dx * fsum(d * v for d, v in zip(h, u)),
                "energy_per_m": _RHO
                * dx
                * fsum(
                    d * (0.5 * v * v + _G * (1 + z + d / 2))
                    for d, v, z in zip(h, u, bed)
                ),
            }
        )
    return {
        "x": x,
        "bed": bed,
        "frames": frames,
        "fps": fps,
        "stats": {
            "method": "1D Saint-Venant, hydrostatic Rusanov, one-way disk drag",
            "level_m": level,
            "density_kg_m3": _RHO,
            "gravity_m_s2": _G,
            "particle_drag_s_inv": _DRAG,
            "resistance_s_inv": _LOSS,
            "steps": steps,
            "max_courant": peak_courant,
            "max_relative_mass_error": drift,
            "initial_mass_kg_per_m": area * _RHO,
            "max_speed_m_s": peak_speed,
            "max_surface_excursion_m": max_excursion,
        },
    }
