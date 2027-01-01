"""Operation 22. Directed rigid axes with piecewise-linear play and independent closure checks."""

import math
from bisect import bisect_right
from fractions import Fraction
from itertools import pairwise

from .common import (
    distance_to_segment,
    fields,
    ident,
    integer,
    items,
    need,
    number,
    outcome,
    ratio,
    unit,
    vector,
)

EPS_MM = 0.001
MESH = ("external", "internal", "bevel")


def _cross(a, b):
    return [a[k - 2] * b[k - 1] - a[k - 1] * b[k - 2] for k in range(3)]


def _shift(p, u, d):
    return [x + y * d for x, y in zip(p, u)]


def _pair(link, u, v, p, q, mesh):
    mode = link["type"]
    a, b = (integer(link[key], 1, 100000) for key in ("driving", "driven"))
    need(mode in (*MESH, "shaft", "belt", "crossed_belt"), "不支持的传动形式")
    delta = _shift(q, p, -1)
    perp = math.hypot(*_cross(delta, u))
    sin_axis = math.hypot(*_cross(u, v))
    cos_axis = math.sumprod(u, v)
    signed = 1 if cos_axis >= 0 else -1
    result = {"mode": mode}
    half = Fraction(0)
    initial = Fraction(0)
    if mode in MESH:
        fields(mesh, "module_mm backlash_mm flank")
        module = number(mesh["module_mm"], 1e-4, 1000)
        clearance = number(mesh["backlash_mm"], 0, module * math.pi / 2)
        side = integer(mesh["flank"], -1, 1)
        r1, r2 = module * a / 2, module * b / 2
        half = Fraction(str(math.degrees(clearance / (2 * r2))))
        initial = side * half
        result.update(radii_mm=[r1, r2], backlash_deg=float(2 * half))
    if mode == "bevel":
        # Line closest points must coincide. Pitch-cone generators then have
        # the same length and lie between the two rays from the common apex.
        need(sin_axis > 1e-5, "锥齿轮轴线近平行，锥顶不确定")
        du, dv = math.sumprod(delta, u), math.sumprod(delta, v)
        s = (du - cos_axis * dv) / (sin_axis * sin_axis)
        t = (cos_axis * du - dv) / (sin_axis * sin_axis)
        apex = _shift(p, u, s)
        error = math.dist(apex, _shift(q, v, t))
        need(
            error <= EPS_MM and min(abs(s), abs(t)) > EPS_MM,
            "锥齿轮轴线异面或节圆中心落在锥顶",
        )
        same = 1 if s * t > 0 else -1
        theta = math.atan2(sin_axis, same * cos_axis)
        angle = math.atan2(r1, abs(s)) + math.atan2(r2, abs(t))
        cone = max(math.hypot(s, r1), math.hypot(t, r2))
        need(
            abs(theta - angle) * cone <= EPS_MM
            and abs(math.hypot(s, r1) - math.hypot(t, r2)) <= EPS_MM,
            "节锥不相切或锥距不一致",
        )
        signed = -same
        result.update(
            apex_mm=apex, axis_error_mm=error, shaft_angle_deg=math.degrees(theta)
        )
    else:
        need(sin_axis <= 1e-9, "非锥齿轮仅支持平行轴")
        if mode == "shaft":
            need(perp <= EPS_MM and a == b, "同轴轴心偏移或速比错误")
        else:
            need(perp > EPS_MM, "传动轴心重合")
        if mode in ("internal", "external"):
            expected = (r1 + r2) if mode == "external" else abs(r1 - r2)
            need(expected > 0, "内啮合不能采用相同齿数")
            need(abs(expected - perp) <= EPS_MM, "实际中心距和理论节圆不符")
            result["centre_residual_mm"] = perp - expected
        if mode in ("external", "crossed_belt"):
            signed = -signed
        result["axis_distance_mm"] = perp
    k = Fraction(signed * a, b)
    result["ratio"] = [k.numerator, k.denominator]
    return k, half, initial, result


def _motion(rpm, steps, phase, last, fps):
    curve = [(0, phase)]
    for event in items(steps, 64, 0):
        fields(event, "frame rpm")
        frame = integer(event["frame"], curve[-1][0] + 1, last - 1)
        f, x = curve[-1]
        curve.append((frame, x + 6 * rpm * (frame - f) / fps))
        rpm = ratio(event["rpm"], -1e6, 1e6)
    f, x = curve[-1]
    curve.append((last, x + 6 * rpm * (last - f) / fps))
    return curve


def _play(curve, k, phase, half, initial):
    """Position inside the gap remains fixed until a flank makes contact."""
    result = [(0, phase)]
    zero = curve[0][1]
    for (a, start), (b, end) in pairwise(curve):
        left = phase + initial + k * (start - zero)
        right = phase + initial + k * (end - zero)
        current = result[-1][1]
        actual = max(right - half, min(right + half, current))
        if current != actual and half:
            # Solve in frame fractions, not sampled at the next whole frame.
            contact = current + (half if right > left else -half)
            t = a + (b - a) * (contact - left) / (right - left)
            if a < t < b:
                result.append((t, current))
        result.append((b, actual))
    return result


def _at(curve, f):
    i = bisect_right(curve, f, key=lambda row: row[0]) - 1
    t, x = curve[i]
    if f == t:
        return x
    stop, last = curve[i + 1]
    return x + (last - x) * (f - t) / (stop - t)


def _closure(row, paths):
    fields(row, "a b numerator denominator phase_deg")
    a, b = ident(row["a"]), ident(row["b"])
    need(a != b and a in paths and b in paths, "闭环引用无效")
    k = Fraction(
        integer(row["numerator"], -100000, 100000),
        integer(row["denominator"], 1, 100000),
    )
    need(k, "闭环比值不能为零")
    offset = ratio(row["phase_deg"], -3600, 3600)
    error = paths[b][0][1] - k * paths[a][0][1] - offset
    winding = (error + 180) // 360
    knots = {t for name in (a, b) for t, _ in paths[name]}
    residuals = [
        (abs(_at(paths[b], f) - k * _at(paths[a], f) - offset - 360 * winding), f)
        for f in knots
    ]
    peak, at = max(residuals, key=lambda v: (v[0], -v[1]))
    return {
        "a": a,
        "b": b,
        "knots": len(knots),
        "frame": float(at),
        "max_unwrapped_error_deg": float(peak),
        "resolved": peak <= Fraction(1, 10),
    }


def _slider(slider, guide, paths, axes, centres):
    fields(slider, "shaft crank_mm rod_mm limits_mm")
    fields(guide, "direction offset_mm axial_mm")
    key = ident(slider["shaft"])
    need(key in paths, "曲柄没有对应轴")
    r = number(slider["crank_mm"], 1e-4, 1e5)
    length = number(slider["rod_mm"], 1e-4, 1e5)
    lo, hi = vector(slider["limits_mm"], 2)
    need(lo < hi, "滑块限位顺序错误")
    n = axes[key]
    u = unit(vector(guide["direction"]))
    need(abs(math.sumprod(n, u)) <= 1e-10, "导轨方向需与曲柄轴正交")
    v = _cross(n, u)
    h = number(guide["axial_mm"])
    e = number(guide["offset_mm"])
    need(length > math.hypot(h, r + abs(e)), "偏置连杆不能整周旋转或存在奇异点")
    projected = math.sqrt(length**2 - h**2)
    origin = centres[key]
    base = _shift(_shift(origin, n, h), v, e)

    def measure(phase):
        angle = math.radians(float(phase % 360))
        x, y = r * math.cos(angle), r * math.sin(angle)
        s = x + math.sqrt(max(0, projected**2 - (e - y) ** 2))
        crank = _shift(_shift(origin, u, x), v, y)
        rail = _shift(base, u, s)
        return {
            "crank_xyz_mm": crank,
            "slider_xyz_mm": rail,
            "slider_mm": s,
            "rod_error_mm": abs(math.dist(crank, rail) - length),
        }

    # Extrema for the forward assembly branch occur at projected collinearity.
    phases = [x for _, x in paths[key]]
    lower, upper = min(phases), max(phases)
    travel = [measure(x)["slider_mm"] for x in (lower, upper)]
    for sep, shift in ((projected + r, 0), (projected - r, 180)):
        angle = math.degrees(math.asin(e / sep)) + shift
        if math.ceil((float(lower) - angle - 1e-9) / 360) <= math.floor(
            (float(upper) - angle + 1e-9) / 360
        ):
            travel.append(math.sqrt(max(0, sep * sep - e * e)))
    low, high = min(travel), max(travel)
    return key, measure, [low, high], low >= lo - 1e-9 and high <= hi + 1e-9


def _orbit(origin, axis, local):
    centre = _shift(origin, axis, math.sumprod(axis, local))
    radial = _shift(local, axis, -math.sumprod(axis, local))
    tangent = _cross(axis, radial)

    def point(phase):
        theta = math.radians(float(phase % 360))
        return _shift(_shift(centre, radial, math.cos(theta)), tangent, math.sin(theta))

    return point, math.hypot(*radial)


def _rod(row, paths, axes, centres):
    """Bound the entire 3D rod length between phase knots using chord error."""
    fields(row, "a b local_a_mm local_b_mm length_mm tolerance_mm")
    a, b = ident(row["a"]), ident(row["b"])
    need(a != b and a in axes and b in axes, "空间连杆轴号无效")
    target = number(row["length_mm"], 0.001, 1e6)
    tolerance = number(row["tolerance_mm"], 1e-5, min(1, target / 2))
    first, r1 = _orbit(centres[a], axes[a], vector(row["local_a_mm"]))
    second, r2 = _orbit(centres[b], axes[b], vector(row["local_b_mm"]))
    knots = sorted({t for k in (a, b) for t, _ in paths[k]})

    def pose(t):
        x, y = _at(paths[a], t), _at(paths[b], t)
        return t, x, y, _shift(first(x), second(y), -1)

    stack = list(pairwise(map(pose, knots)))
    bound = 0.0
    checks = 0
    status = {"a": a, "b": b, "resolved": False}
    while stack:
        if checks >= 8192:
            return {**status, "checks": checks, "reason": "subdivision_limit"}
        checks += 1
        left, right = stack.pop()
        for t, _, _, p in (left, right):
            error = abs(math.hypot(*p) - target)
            if error > tolerance:
                return {
                    **status,
                    "checks": checks,
                    "reason": "rod_length",
                    "frame": float(t),
                    "error_mm": error,
                }
        # Each orbit deviates from its chord by at most max(|x''|)/8 for
        # normalized interval time. Sum both errors for the relative vector.
        halo = (
            r1 * math.radians(float(right[1] - left[1])) ** 2
            + r2 * math.radians(float(right[2] - left[2])) ** 2
        ) / 8
        lo = distance_to_segment((0, 0, 0), left[3], right[3]) - halo
        hi = max(math.hypot(*left[3]), math.hypot(*right[3])) + halo
        err = max(target - lo, hi - target) + 1e-6
        if err <= tolerance:
            bound = max(bound, err)
        else:
            if float(right[0] - left[0]) < 1e-10:
                return {**status, "checks": checks, "reason": "resolution_limit"}
            middle = pose(Fraction(left[0] + right[0], 2))
            stack.extend(((left, middle), (middle, right)))
    return {**status, "checks": checks, "resolved": True, "upper_error_mm": bound}


def solve(d):
    fields(
        d, "drive frames motor_axis axes centres_mm offsets_deg closure slider spatial"
    )
    drive = fields(d["drive"], "motor rpm fps tolerance_rpm links")
    extra = fields(
        d["spatial"],
        "rpm_steps meshes guide rods"
        if "rods" in d["spatial"]
        else "rpm_steps meshes guide",
    )
    motor = ident(drive["motor"])
    fps = ratio(drive["fps"], 1, 240)
    count = integer(d["frames"], 2, 12000)
    tol = ratio(drive["tolerance_rpm"], 0, 1)
    rpm = {motor: ratio(drive["rpm"], -1e6, 1e6)}
    waiting = {}
    for row in items(drive["links"], 20):
        fields(row, "parent id type driving driven observed_rpm")
        key = ident(row["id"])
        need(key != motor and key not in waiting, "重复驱动件")
        waiting[key] = row
    keys = {motor, *waiting}
    need(count * len(keys) <= 100000, "轴数与帧数乘积超限")
    for name, required in [
        ("centres_mm", keys),
        ("axes", set(waiting)),
        ("offsets_deg", keys),
    ]:
        need(type(d[name]) is dict and set(d[name]) == required, "轴线、中心或初相缺失")
    mesh = extra["meshes"]
    need(
        type(mesh) is dict
        and set(mesh) == {k for k, v in waiting.items() if v["type"] in MESH},
        "须逐对提供齿轮模数与齿隙",
    )
    axes = {
        motor: unit(vector(d["motor_axis"])),
        **{k: unit(vector(v)) for k, v in d["axes"].items()},
    }
    centres = {k: vector(v) for k, v in d["centres_mm"].items()}
    offsets = {k: ratio(v, -3600, 3600) for k, v in d["offsets_deg"].items()}
    paths = {
        motor: _motion(rpm[motor], extra["rpm_steps"], offsets[motor], count - 1, fps)
    }
    rpm_limit = {
        motor: max(
            [abs(rpm[motor])]
            + [abs(ratio(step["rpm"], -1e6, 1e6)) for step in extra["rpm_steps"]]
        )
    }
    wrong = []
    connections = {}
    while waiting:
        pending = {}
        for key, row in waiting.items():
            parent = ident(row["parent"])
            if parent not in rpm:
                pending[key] = row
                continue
            k, half, initial, detail = _pair(
                row,
                axes[parent],
                axes[key],
                centres[parent],
                centres[key],
                mesh.get(key),
            )
            rpm[key] = rpm[parent] * k
            rpm_limit[key] = rpm_limit[parent] * abs(k)
            need(rpm_limit[key] <= 1e6, "分段转速超限")
            observed = ratio(row["observed_rpm"], -1e6, 1e6)
            if abs(observed - rpm[key]) > tol or rpm[key] * observed < 0:
                wrong.append(key)
            paths[key] = _play(paths[parent], k, offsets[key], half, initial)
            need(all(abs(x) <= 1e10 for _, x in paths[key]), "相位溢出")
            connections[key] = {
                **detail,
                "parent": parent,
                "knots": [[float(f), float(x)] for f, x in paths[key]],
            }
        need(len(pending) < len(waiting), "驱动树缺根或存在循环")
        waiting = pending
    closure = [_closure(row, paths) for row in items(d["closure"], 24, 0)]
    unresolved = any(not c["resolved"] for c in closure)
    issues = []
    if unresolved:
        issues.append("闭环残差超过 0.1°，禁止导出")
    rods = [
        _rod(row, paths, axes, centres) for row in items(extra.get("rods", []), 8, 0)
    ]
    if any(not rod["resolved"] for rod in rods):
        unresolved = True
        issues.append("空间连杆闭合超差或细分未收敛，禁止导出")
    if wrong:
        issues.append("初始传动比对应的转速或方向不符")
    pin, measure, travel, safe = _slider(
        d["slider"], extra["guide"], paths, axes, centres
    )
    if not safe:
        issues.append("连续行程越限，禁止导出")
    frames = []
    for i in range(count):
        phase = {k: _at(path, i) for k, path in paths.items()}
        frames.append(
            {
                "frame": i,
                "phase_deg": {k: float(x) for k, x in phase.items()},
                **measure(phase[pin]),
            }
        )
    return outcome(
        issues,
        uncertain=unresolved,
        frames=frames,
        rpm={k: float(v) for k, v in rpm.items()},
        axes=axes,
        degrees_per_frame={k: float(6 * v / fps) for k, v in rpm.items()},
        connections=connections,
        mismatched=wrong,
        travel_mm=travel,
        closure=closure,
        rods=rods,
        export_enabled=not issues,
        scope="固定轴理想节圆与节锥、无滑差带、准静态齿侧游隙和偏置滑块。rpm 为初段理想接触转速，实际相位按分段曲线。未验证齿形、载荷、冲击或制造精度。",
    )
