"""SI, local planar interface. Independent sphere reference and hydrostatic pressure patches."""

from math import cos, dist, fsum, hypot, isfinite, pi, sin, sqrt, tau

from .cg_fluid import RHO, G
from .cg_phase import quadrature


def _valid(x, low, high):
    if type(x) not in (int, float) or not low <= x <= high or not isfinite(x):
        raise ValueError("物理量超出支持范围")
    return x


def _unit(normal):
    if not isinstance(normal, (tuple, list)) or len(normal) != 3:
        raise ValueError("请指定三维向上法向")
    v = tuple(_valid(x, -1e6, 1e6) for x in normal)
    length = hypot(*v)
    if length < 1e-12:
        raise ValueError("法向不可退化")
    return tuple(x / length for x in v)


def _cross(x, y):
    return tuple(x[k - 2] * y[k - 1] - x[k - 1] * y[k - 2] for k in range(3))


def _dot(x, y):
    return fsum(a * b for a, b in zip(x, y, strict=True))


def cap(radius, depth, normal=(0, 1, 0), density=RHO, gravity=G):
    """Depth is signed centre depth. Positive enters fluid, outward normal opposes gravity."""
    r = _valid(radius, 1e-8, 1e3)
    d = _valid(depth, -1e4, 1e4)
    rho = _valid(density, 1e-6, 1e6)
    g = _valid(gravity, 1e-6, 1e3)
    n = _unit(normal)
    h = max(0, min(2 * r, r + d))
    volume = pi * h * h * (r - h / 3)
    return {
        "volume_m3": volume,
        "wet_area_m2": 2 * pi * r * h,
        "fraction": volume / (4 * pi * r**3 / 3),
        "force_n": [rho * g * volume * x for x in n],
    }


def wet_fraction(shells, scaled_depth, normal):
    """Apply production node locations to a sharp plane, splitting exact ties equally."""
    n = _unit(normal)
    d = _valid(scaled_depth, -1e12, 1e12)
    terms = []
    for p, weight in quadrature(shells):
        q = _dot(p, n)
        terms.append(weight * (0.5 if q == d else float(q < d)))
    return fsum(terms)


def integrate(radius, depth, normal=(0, 1, 0), density=RHO, gravity=G, pressure=None):
    """Integrate inward gauge-pressure traction over the actual wet surface.

    The default is hydrostatic. Optional pressure(offset_m, local_depth_m)
    supplies nonnegative gauge pressure in Pa. A custom field has no exactness guarantee.
    """
    r = _valid(radius, 1e-8, 1e3)
    d = _valid(depth, -1e4, 1e4)
    rho = _valid(density, 1e-6, 1e6)
    g = _valid(gravity, 1e-6, 1e3)
    n = _unit(normal)
    if pressure is not None and not callable(pressure):
        raise ValueError("压力采样器无效")
    seed = (1, 0, 0) if abs(n[0]) < 0.8 else (0, 1, 0)
    u = _unit(_cross(seed, n))
    v = _cross(n, u)
    patches = []
    # Integrate in cap height h rather than polar angle. dA = R dh dφ.
    height = min(2 * r, max(0, r + d))
    if height > 0:
        for sign in (-1, 1):
            z = height * (1 + sign / sqrt(3)) / 2
            cosine = z / r - 1
            sine = sqrt(max(0, z * (2 * r - z))) / r
            local = (r + d) - z
            for j in range(8):
                theta = tau * j / 8
                s = [
                    cosine * n[k] + sine * (cos(theta) * u[k] + sin(theta) * v[k])
                    for k in range(3)
                ]
                offset = tuple(r * x for x in s)
                p = (
                    rho * g * local
                    if pressure is None
                    else _valid(pressure(offset, local), 0, 1e14)
                )
                area = tau * r * height / 16
                patches.append(
                    {
                        "offset_m": offset,
                        "depth_m": local,
                        "area_m2": area,
                        "pressure_pa": p,
                        "force_n": [-p * area * x for x in s],
                    }
                )
    total = [fsum(row["force_n"][k] for row in patches) for k in range(3)]
    if d >= r and pressure is None:
        # A uniform pressure acts on the entire closed sphere and integrates to zero.
        # Remove it analytically to avoid subtracting huge nearly equal pressures.
        total = [
            fsum(
                rho
                * g
                * _dot(row["offset_m"], n)
                * row["area_m2"]
                * row["offset_m"][k]
                / r
                for row in patches
            )
            for k in range(3)
        ]
    return {
        "patches": patches,
        "force_n": total,
        "reaction_n": [-x for x in total],
        "hydrostatic": pressure is None,
    }


def compare(radius, depth, normal):
    ref = cap(radius, depth, normal)
    surface = integrate(radius, depth, normal)
    full = 4 * pi * radius**3 / 3 * RHO * G
    row = {
        "normal": list(normal),
        "depth_over_radius": depth / radius,
        "reference": ref,
        "surface_n": surface["force_n"],
        "surface_error": dist(surface["force_n"], ref["force_n"]) / full,
    }
    for shells in (1, 2):
        wet = wet_fraction(shells, depth / radius, normal)
        row[str(14 * shells)] = {"wet": wet, "error": abs(wet - ref["fraction"])}
    return row
