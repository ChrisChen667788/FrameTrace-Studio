"""Stateless industrial review operations 19–26. Never a manufacturing approval."""

import json
from copy import deepcopy

from ..advisor.plant import ACTIONS
from .collision import collision
from .common import digest, need
from .motion import drive, sampling
from .paths import belt, trace
from .sections import section
from .visual import disc, screen

_OPERATIONS = {
    19: section,
    20: trace,
    21: screen,
    22: drive,
    23: disc,
    24: belt,
    25: sampling,
    26: collision,
}


def run(n: int, data: dict) -> dict:
    need(
        type(n) is int and n in _OPERATIONS and type(data) is dict, "操作编号或参数无效"
    )
    try:
        before = digest(data)
        report = _OPERATIONS[n](data)
        report.update(operation=n, source_sha256=before)
        json.dumps(report, allow_nan=False)
        return report
    except (
        KeyError,
        TypeError,
        IndexError,
        RecursionError,
        ArithmeticError,
        UnicodeError,
        AttributeError,
    ) as exc:
        raise ValueError("检查参数、单位与数据结构") from exc


def examples() -> dict[int, dict]:
    phases = deepcopy(ACTIONS["plant_disc"]["example"])
    return {
        19: {
            "part": "P1",
            "radius_mm": 25,
            "depth_mm": 10,
            "holes": [
                {"x": 0, "y": 0, "radius_mm": 8},
                {"x": 16, "y": 0, "radius_mm": 3},
            ],
            "z_mm": 4,
            "tolerance_mm": 0.04,
            "wall_guard_mm": 1,
            "teaching_mesh": None,
        },
        20: {
            "trace": {
                "particle": "G1",
                "ports": ["feed", "under"],
                "path": [
                    {"id": i, "p": p}
                    for i, p in zip(
                        ["feed", "turn1", "turn2", "under"],
                        [[0, 0, 0], [30, 0, 0], [30, 30, 0], [30, 30, -30]],
                    )
                ],
                "first": 0,
                "last": 80,
            },
            "mount": {
                "part": "Rotor",
                "pivot_mm": [0, 0, 0],
                "axis": [0, 0, 1],
                "start_deg": 0,
                "turn_deg": 90,
                "start_mm": [0, 0, 0],
                "end_mm": [0, 0, 20],
            },
            "pause_frames": {"turn1": 8},
            "camera_offset_mm": [80, -80, 40],
            "fps": 24,
        },
        21: {
            "screen": deepcopy(ACTIONS["plant_screen"]["example"]),
            "orientation": "landscape",
            "colour": True,
            "frames": 20,
        },
        22: {
            "drive": deepcopy(ACTIONS["plant_drive"]["example"]),
            "frames": 31,
            "motor_axis": [0, 0, 1],
            "axes": {"A": [0, 0, 1], "B": [0, 0, 1]},
            "centres_mm": {"M": [0, 0, 0], "A": [0, 0, 5], "B": [60, 0, 5]},
            "offsets_deg": {"M": 0, "A": 0, "B": 0},
            "closure": [
                {"a": "M", "b": "B", "numerator": -1, "denominator": 5, "phase_deg": 0}
            ],
            "slider": {
                "shaft": "B",
                "crank_mm": 8,
                "rod_mm": 25,
                "limits_mm": [17, 33],
            },
        },
        23: {
            "disc": phases,
            "sectors": [f"F{i}" for i in range(1, 9)],
            "turn_deg": 45,
            "stop_at": 24,
            "occluded": [15, 16],
            "subtitles": {p["phase"]: p["start"] for p in phases["phases"]},
            "observations": [
                {"frame": t, "sector": "F3"} for t in range(60) if t not in (15, 16)
            ],
            "camera": "C1",
            "fixed_blade_deg": 135,
        },
        24: {
            "origin": "chute",
            "destination": "bin",
            "start_frame": 10,
            "fps": 24,
            "audio_hz": 48000,
            "legs": [
                {
                    "id": "B1",
                    "source": "chute",
                    "target": "hopper",
                    "path_m": [[0, 0, 0], [2, 0, 0], [5, 0, 0]],
                    "start_m_s": 1,
                    "end_m_s": 3,
                    "dwell_s": 0.25,
                    "transition_s": 0.25,
                    "arrive_frame": 70,
                    "locked": True,
                },
                {
                    "id": "B2",
                    "source": "hopper",
                    "target": "bin",
                    "path_m": [[5, 0, 0], [5, 3, 0]],
                    "start_m_s": 1,
                    "end_m_s": 1,
                    "dwell_s": 0,
                    "transition_s": 0,
                    "arrive_frame": 154,
                    "locked": False,
                },
            ],
        },
        25: {
            "rpm": 75,
            "repeats": 6,
            "stride": 1,
            "shutter_deg": 120,
            "max_blur_cycles": 0.25,
        },
        26: {
            "bodies": [
                {
                    "id": "A",
                    "radius_mm": 1,
                    "half_length_mm": 3,
                    "unit_axis": [1, 0, 0],
                    "spin_axis": [0, 0, 1],
                },
                {
                    "id": "B",
                    "radius_mm": 1,
                    "half_length_mm": 3,
                    "unit_axis": [0, 1, 0],
                    "spin_axis": [0, 0, 1],
                },
            ],
            "keys": [
                {
                    "frame": frame,
                    "poses": {
                        "A": {"centre_mm": [0, 0, z], "angle_deg": 0},
                        "B": {"centre_mm": [0, 0, 0], "angle_deg": 0},
                    },
                }
                for frame, z in ((0, -10), (20, 10))
            ],
            "clearance_mm": 0,
            "uncertainty_mm": 0.0001,
            "budget": 256,
            "resolution_frames": 0.001,
        },
    }
