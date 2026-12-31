"""Illustrative three-stage expansion and motion for a cutaway, not a steam solver."""

from math import cos, isfinite, pi, sin

STAGES = (-1.5, 0.0, 1.5)
RPM = 6.0
ROW_LENGTH = 1.5


def expansion(mass_kg_s=2.0, total_enthalpy_kj_kg=(3200.0, 3080.0, 2970.0, 2870.0)):
    """Steady, adiabatic control volume, negligible elevation and bearing loss."""
    h = tuple(total_enthalpy_kj_kg)
    if len(h) != 1 + len(STAGES) or not all(
        type(v) in (int, float) and isfinite(v) and v > 0 for v in (mass_kg_s, *h)
    ):
        raise ValueError("需要正流量与四个有限正比总焓示例值")
    if not all(h[i] > h[i + 1] for i in range(len(STAGES))):
        raise ValueError("示例中各做功级出口比总焓须降低")
    transfer = [mass_kg_s * (h[i] - h[i + 1]) for i in range(len(STAGES))]
    if not isfinite(mass_kg_s * h[0]):
        raise ValueError("参数超出计算范围")
    return {
        "basis": "绝热稳态示例，忽略高差与机械损失。比总焓包括动能项。示教转速不参与能量计算。",
        "mass_kg_s": mass_kg_s,
        "total_enthalpy_kj_kg": list(h),
        "stage_kw": transfer,
        "shaft_kw": sum(transfer),
        "inlet_kw": mass_kg_s * h[0],
        "outlet_kw": mass_kg_s * h[-1],
    }


def tip(stage):
    return 1.13 + 0.18 * stage


def path(x, band):
    """Illustration outside the swept tips, so paths never pass through rotor blades."""
    theta = (
        2.46
        + band * 0.096
        + 0.054 * sin(2 * pi * (x + 0.18) / ROW_LENGTH)
        + 0.026 * sin(x * 3.1 + band)
    )
    radius = 1.53 + 0.12 * x + 0.012 * cos(3 * x + band * 1.6)
    return (x, radius * cos(theta), radius * sin(theta))


def transit(t, index):
    """Ease into and out of view instead of wrapping across the entire camera."""
    fraction = index * 0.133 + t * (0.86 + 0.055 * cos(index))
    return -3.0 + fraction * 6.0
