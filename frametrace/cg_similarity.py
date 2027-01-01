"""Read-only rotational Froude comparison for the partial-fill study.

Use Fr = omega² R / g (centripetal/gravitational acceleration). A candidate
equal-Fr time scale alone does not match fragmentation, viscosity or geometry.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from .cg_field import Source, code, number, require, witness
from .cg_fluid import HZ, G
from .cg_fluid_audit import config
from .fusion import SCALE, moment
from .storage_profile import storage_root


def scaled(radius, omega, target):
    radius = number(radius, 1e-6)
    target = number(target, 1e-6)
    omega = number(omega, -1e5, 1e5)
    ratio = target / radius
    factor = math.sqrt(ratio)
    speed = omega / factor
    return {
        "radius_m": target,
        "radial_ratio": ratio,
        "time_factor": factor,
        "fr_if_original_omega": omega**2 * target / G,
        "equal_fr_omega_rad_s": speed,
        "equal_fr_rpm": abs(speed) * 60 / math.tau,
        "equal_fr_check": speed**2 * target / G,
    }


def observations(case, unit, window, diameter_mm, rpm, survey: Source, meter: Source):
    """Require two independent record types, scoped to one unit and window."""
    code(case)
    code(unit)
    code(window)
    diameter_mm = number(diameter_mm, 1)
    rpm = number(rpm, 1e-6)
    require(
        isinstance(survey, Source)
        and isinstance(meter, Source)
        and survey.sha256 != meter.sha256,
        "Separate survey and tachometer receipts required",
    )
    context = {"case": case, "unit": unit, "window": window}
    witness(
        survey, "survey", **context, working_diameter_mm=diameter_mm, inside_liner=True
    )
    witness(meter, "tachometer", **context, measured_rpm=rpm, drum_shaft=True)
    return {
        **context,
        "scope": "operator_records_only",
        "working_diameter_mm": diameter_mm,
        "measured_rpm": rpm,
        "measured_fr": (math.tau * rpm / 60) ** 2 * diameter_mm / (2000 * G),
        "survey_sha256": survey.sha256,
        "meter_sha256": meter.sha256,
    }


def _design(field):
    require(
        field["schema"] == "frametrace.cg-field.v1"
        and field["checks"]["mill"]["op"] == "mill_spec",
        "Missing design extraction",
    )
    item = field["checks"]["mill"]["result"]
    require(
        item["scope"] == "design_only" and item["working_diameter_mm"] is None,
        "An as-built diameter cannot be introduced in a design record",
    )
    diameter = number(item["nominal_diameter_mm"], 1)
    length = number(item["nominal_length_mm"], 1)
    a, b = item["excerpts"][:2]
    require(
        a["page"] != b["page"] and a["source"] == b["source"],
        "Need table and process on two pages",
    )
    sources = [
        s
        for s in field["sources"]
        if s["kind"] == "design_pdf" and s["id"] == a["source"]
    ]
    require(
        len(sources) == 1 and re.fullmatch("[a-f0-9]{64}", sources[0]["sha256"]),
        "Missing design digest",
    )
    for entry in (a, b):
        matches = re.findall(
            r"[ΦφØ](\d+(?:\.\d+)?)(mm|m)[×x](\d+(?:\.\d+)?)(mm|m)", entry["quote"], re.IGNORECASE
        )
        require(
            entry["scope"] == "design_only" and len(matches) == 1,
            "Ambiguous nominal size",
        )
        d, du, l, lu = matches[0]
        require(
            math.isclose(float(d) * (1000 if du.lower() == "m" else 1), diameter)
            and math.isclose(float(l) * (1000 if lu.lower() == "m" else 1), length),
            "Nominal size conflicts with design",
        )
    return diameter / 1000, length / 1000, [a["page"], b["page"]], sources[0]["sha256"]


def compare(field, sim, *, proof=None):
    case = config(sim)
    nominal, length, pages, source = _design(field)
    # No explicit radius in v1. Independently derive the circle from every bed point.
    radii = [math.hypot(x, y) for x, y in zip(sim["x"], sim["bed"], strict=True)]
    radius = math.fsum(radii) / len(radii)
    require(
        all(math.isclose(r, radius, abs_tol=1e-12) for r in radii), "Non-circular bed"
    )
    if "radius" in sim:
        require(
            math.isclose(number(sim["radius"], 1e-6), radius),
            "Radius disagrees with bed",
        )
    omega = case.omega
    scene = scaled(radius, omega, radius * SCALE)
    design = scaled(radius, omega, nominal / 2)
    times = []
    for start in (481, 721, 961):
        t0 = moment(start)[2] / HZ
        t1 = moment(start + 239)[2] / HZ
        require(t1 <= sim["frames"][-1]["t"], "Missing source times")
        times.append(
            {
                "first_frame": start,
                "last_frame": start + 239,
                "simulation_interval_s": [t0, t1],
                "scene_equal_fr_duration_s": (t1 - t0) * scene["time_factor"],
                "nominal_equal_fr_duration_s": (t1 - t0) * design["time_factor"],
            }
        )
    actual = None
    if proof is not None:
        actual = observations(code(field["case"]), **proof)
        actual["comparison"] = scaled(
            radius, omega, actual["working_diameter_mm"] / 2000
        )
    return {
        "schema": "frametrace.cg-similarity.v1",
        "definition": "rotational Fr = omega^2 R / g",
        "g_m_s2": G,
        "simulation": {
            "radius_m": radius,
            "radius_basis": "x and bed, SI",
            "omega_rad_s": omega,
            "rpm": abs(omega) * 60 / math.tau,
            "fr": omega**2 * radius / G,
        },
        "render_geometry_only": scene,
        "design_only": {
            **design,
            "nominal_diameter_m": nominal,
            "nominal_length_m": length,
            "design_sha256": source,
            "pages": pages,
        },
        "shot_intervals": times,
        "operating_observations": actual,
        "missing": ["working_diameter_inside_liner", "measured_shaft_rpm"]
        if actual is None
        else ["independent_review"],
        "limits": [
            "nominal dimensions are not the working bore",
            "visual scale is not a calibration",
            "clip frequency, cuts and replay speed excluded",
            "rotational Fr alone does not establish full similitude",
        ],
        "calibrated": False,
        "simulation_updates": [],
    }


def generate(field_path, simulation_path, dest):
    root = storage_root()
    if root and root / "projects" not in dest.resolve().parents:
        raise ValueError("Expected an external project directory")
    data = [p.read_bytes() for p in (field_path, simulation_path)]
    result = compare(*(json.loads(raw) for raw in data))
    result["input_sha256"] = {
        name: hashlib.sha256(raw).hexdigest()
        for name, raw in zip(("field", "simulation"), data, strict=True)
    }
    payload = json.dumps(result, allow_nan=False, indent=2).encode()
    with dest.open("xb") as f:
        f.write(payload)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("field", "simulation", "dest"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    print(json.dumps(generate(args.field, args.simulation, args.dest), indent=2))
