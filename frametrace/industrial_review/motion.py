"""Analytic frame clocks, constrained drive chains, and shutter sampling."""

import math
from fractions import Fraction

from ..advisor.plant import plant_sampling
from .common import (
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


def drive(d):
    if "spatial" in d:
        from .spatial_drive import solve

        return solve(d)
    fields(d, "drive frames motor_axis axes centres_mm offsets_deg closure slider")
    drive = fields(d["drive"], "motor rpm fps tolerance_rpm links")
    source = ident(drive["motor"])
    fps = ratio(drive["fps"], 1, 240)
    count = integer(d["frames"], 2, 1200)
    rpm = {source: ratio(drive["rpm"], -1e6, 1e6)}
    tol = ratio(drive["tolerance_rpm"], 0, 1)
    axes = {source: unit(vector(d["motor_axis"]))}
    waiting = {}
    for l in items(drive["links"], 20):
        fields(l, "parent id type driving driven observed_rpm")
        key = ident(l["id"])
        need(key != source and key not in waiting, "重复驱动件")
        waiting[key] = l
    need(
        type(d["axes"]) is dict and set(d["axes"]) == set(waiting), "各关节须有轴线方向"
    )
    centres = d["centres_mm"]
    need(
        type(centres) is dict and set(centres) == {source, *waiting},
        "所有轴线需要中心位置",
    )
    centres = {k: vector(p) for k, p in centres.items()}
    issues = []
    wrong = []
    # A directed tree supplies the independent speeds. Closure constraints
    # must never be solved by overwriting one of these speeds.
    while waiting:
        pending = {}
        for key, l in waiting.items():
            parent = ident(l["parent"])
            if parent not in rpm:
                pending[key] = l
                continue
            a, b = integer(l["driving"], 1, 100000), integer(l["driven"], 1, 100000)
            mode = l["type"]
            need(mode in ("shaft", "external", "internal", "belt"), "传动类型不受支持")
            need(mode != "shaft" or a == b, "同轴比必须为一")
            axis = unit(vector(d["axes"][key]))
            need(
                math.dist(axis, axes[parent]) <= 1e-7,
                "仅支持同方向平行轴，异轴传动须另行求解",
            )
            shift = [a - b for a, b in zip(centres[key], centres[parent])]
            normal = math.hypot(
                *(
                    axis[i - 2] * shift[i - 1] - axis[i - 1] * shift[i - 2]
                    for i in range(3)
                )
            )
            need(
                normal <= 1e-6 if mode == "shaft" else normal > 1e-6,
                "同轴或平行轴间距不符",
            )
            axes[key] = axis
            rpm[key] = rpm[parent] * Fraction(-a if mode == "external" else a, b)
            need(abs(rpm[key]) <= 1e6, "驱动速度溢出")
            observed = ratio(l["observed_rpm"], -1e6, 1e6)
            if abs(rpm[key] - observed) > tol or rpm[key] * observed < 0:
                wrong.append(key)
        need(len(pending) < len(waiting), "父级缺失或驱动树形成闭环")
        waiting = pending
    if wrong:
        issues.append("观测转速或方向不符")
    offsets = d["offsets_deg"]
    need(type(offsets) is dict and set(offsets) == set(rpm), "所有驱动件均须指定零相位")
    offsets = {k: ratio(o, -3600, 3600) for k, o in offsets.items()}
    delta = {k: 6 * v / fps for k, v in rpm.items()}
    closure = []
    for c in items(d["closure"], 24, 0):
        fields(c, "a b numerator denominator phase_deg")
        a, b = ident(c["a"]), ident(c["b"])
        need(a != b and a in rpm and b in rpm, "闭环引用无效")
        num = integer(c["numerator"], -100000, 100000)
        need(num != 0, "传动比不能为零")
        rel = Fraction(num, integer(c["denominator"], 1, 100000))
        initial = offsets[b] - rel * offsets[a] - ratio(c["phase_deg"], -3600, 3600)
        initial = (initial + 180) % 360 - 180
        rate = delta[b] - rel * delta[a]
        # The unwrapped residual is affine. Endpoint extrema include every
        # interior time, including a slip of a complete turn between samples.
        peak = max(abs(initial), abs(initial + rate * (count - 1)))
        closure.append(
            {
                "a": a,
                "b": b,
                "max_unwrapped_error_deg": float(peak),
                "drift_deg_per_frame": float(rate),
                "resolved": peak <= Fraction(1, 10),
            }
        )
    unresolved = any(not c["resolved"] for c in closure)
    if unresolved:
        issues.append("闭环相位残差超过 0.1°，不得作为已验证动画")
    slider = fields(d["slider"], "shaft crank_mm rod_mm limits_mm")
    pin = ident(slider["shaft"])
    need(pin in rpm, "曲柄没有对应的轴")
    crank = number(slider["crank_mm"], 1e-4, 1e5)
    rod = number(slider["rod_mm"], 1e-4, 1e5)
    need(rod > crank, "连杆必须长于曲柄，奇异机构未求解")
    lo, hi = vector(slider["limits_mm"], 2)
    need(lo < hi, "滑块限位顺序错误")
    frames = []
    for i in range(count):
        phase = {k: offsets[k] + i * delta[k] for k in rpm}
        angle = math.radians(float(phase[pin] % 360))
        x, y = crank * math.cos(angle), crank * math.sin(angle)
        position = x + math.sqrt(rod**2 - y**2)
        frames.append(
            {
                "frame": i,
                "phase_deg": {k: float(v) for k, v in phase.items()},
                "crank_xy_mm": [x, y],
                "slider_mm": position,
                "rod_error_mm": abs(math.hypot(position - x, y) - rod),
            }
        )
    # For the in-line crank the only turning points occur at k*pi. Evaluate
    # them analytically so low frame rates cannot hide overtravel.
    a, b = sorted([offsets[pin], offsets[pin] + (count - 1) * delta[pin]])
    extreme = [frames[0]["slider_mm"], frames[-1]["slider_mm"]]
    for parity in (0, 180):
        if math.ceil((a - parity) / 360) <= math.floor((b - parity) / 360):
            extreme.append(rod + crank if parity == 0 else rod - crank)
    if min(extreme) < lo - 1e-9 or max(extreme) > hi + 1e-9:
        issues.append("连续行程越过机械限位，禁止导出动画")
    return outcome(
        issues,
        uncertain=unresolved,
        mismatched=wrong,
        axes=axes,
        rpm={k: float(v) for k, v in rpm.items()},
        degrees_per_frame={k: float(v) for k, v in delta.items()},
        travel_mm=[min(extreme), max(extreme)],
        closure=closure,
        frames=frames,
        export_enabled=not issues,
        scope="平行轴无滑差教学链与对心曲柄。轴向已核对，已核对同轴件轴心偏移，未验证真实啮合及实体限位。",
    )


def sampling(d):
    fields(d, "rpm repeats stride shutter_deg max_blur_cycles")
    rpm = ratio(d["rpm"], -1e6, 1e6)
    repeats = integer(d["repeats"], 1, 10000)
    stride = integer(d["stride"], 1, 240)
    shutter = ratio(d["shutter_deg"], 0.01, 360)
    limit = ratio(d["max_blur_cycles"], 0.001, 0.5)
    need(rpm != 0, "转速为零，请按静止镜头处理")
    records = []
    issues = []
    for fps in (24, 30, 60):
        a = plant_sampling(
            {"rpm": d["rpm"], "repeats": repeats, "stride": stride, "fps": fps}
        )
        # Physical shutter time is a fraction of the *source* frame, not
        # of the interval between delivered frames after decimation.
        blur = abs(rpm) * repeats * shutter / (60 * fps * 360)
        cap = limit * 60 * fps * 360 / (abs(rpm) * repeats)
        reverse = a["apparent_rpm"] is not None and a["apparent_rpm"] * rpm < 0
        alias = (
            "critical"
            if a["ambiguous"]
            else "still"
            if a["stroboscopic"]
            else "reverse"
            if reverse
            else "undersampled"
            if not a["ok"]
            else "none"
        )
        acceptable = a["ok"] and blur <= limit
        if not acceptable:
            issues.append(f"{fps} fps 存在混叠或曝光拖影超限")
        records.append(
            {
                "fps": fps,
                "alias": alias,
                "blur_cycles": float(blur),
                "recommended_shutter_max_deg": float(min(360, cap)),
                "acceptable": acceptable,
                "analysis": a,
                "samples": [
                    {
                        "frame": t,
                        "physical_deg": float(6 * rpm * t / fps),
                        "pattern_turns": float((rpm * t * repeats / (60 * fps)) % 1),
                    }
                    for t in range(0, fps + 1, stride)
                ],
            }
        )
    return outcome(
        issues,
        uncertain=any(r["analysis"]["ambiguous"] for r in records),
        physical_rpm=float(rpm),
        rates=records,
        acceptable_fps=[r["fps"] for r in records if r["acceptable"]],
        original_stride_min_fps=records[0]["analysis"]["min_integer_fps"],
        full_frame_min_fps=math.floor(abs(rpm) * repeats / 30) + 1,
        scope="一秒周期采样。快门仅限制曝光拖影，无法修复采样混叠。",
    )
