"""Reopen a generated shot with embedded scripts disabled and measure motion."""

import json
import math
import sys
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.process_shot import KEYS, controls
from tools.blender_process_shot import sample, sha


def require(value, message):
    if not value:
        raise ValueError(message)


def blade_count(obj):
    # The builder shares a mesh across each row, with one island per blade.
    parents = list(range(len(obj.data.vertices)))

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    for edge in obj.data.edges:
        i, j = edge.vertices
        parents[root(i)] = root(j)
    return len({root(i) for i in range(len(parents))})


def check(root):
    doc = json.loads((root / "scene.json").read_bytes())
    task = json.loads((root / "task.json").read_bytes())
    shot = task["shot"]
    require(
        sha(root / "scene.blend") == doc["scene"]
        and sha(root / "task.json") == doc["task"],
        "工程或清单变化",
    )
    bpy.ops.wm.open_mainfile(
        filepath=str(root / "scene.blend"), load_ui=False, use_scripts=False
    )
    sc = bpy.context.scene
    r = sc.render
    require(
        (sc.frame_start, sc.frame_end, r.fps, r.fps_base) == (1, 96, 24, 1),
        "时间窗错误",
    )
    require(
        (r.resolution_x, r.resolution_y, r.resolution_percentage)
        == (task["width"], task["width"] * 9 // 16, 100),
        "分辨率不符",
    )
    require(
        sc.camera.data.dof.use_dof
        and r.use_motion_blur
        and abs(r.motion_blur_shutter - controls(task["controls"])["shutter"]) < 1e-5,
        "摄影参数偏离",
    )
    poses = sample(sc)
    error = max(math.dist(a, b) for a, b in zip(poses, doc["poses"], strict=True))
    require(error < 0.0001, "摄影机位置、朝向或焦距不同")
    require(
        len(doc["light_watts"]) == 4
        and abs(sc.view_settings.exposure - doc["ev"]) < 0.001,
        "缺灯或曝光不符",
    )
    for name, table in doc["light_watts"].items():
        for frame, target in zip(KEYS, table, strict=True):
            sc.frame_set(frame)
            require(abs(sc.objects[name].data.energy - target) < 0.005, "灯光动画不符")
        require(max(table) - min(table) > 1, "灯光未发生变化")
    report = {
        "scene": doc["scene"],
        "shot": shot,
        "frames": len(poses),
        "max_pose_delta": error,
        "shutter": r.motion_blur_shutter,
        "lights": len(doc["light_watts"]),
        "external_paths": len(bpy.utils.blend_paths(absolute=True, packed=False)),
    }
    if shot == "charge":
        from tools.process_mill import verify

        require(sc.cycles.transparent_max_bounces >= 24, "剖面反弹深度不足")
        report["charge"] = verify(sc)
    if shot == "steam":
        from frametrace.steam_stage import expansion

        require(expansion() == doc["process"]["energy"], "能量表不一致")
        require(
            all(
                o.hide_render
                for o in sc.objects
                if o.name.startswith(("04 ", "05 ", "FT • Journal"))
            ),
            "检修组件出现在剖面",
        )
        moving = [o for o in sc.objects if o.name.startswith("Rotor · 动叶")]
        fixed = [o for o in sc.objects if o.name.startswith("Guide · 静叶")]
        pulses = [o for o in sc.objects if o.name.startswith("Steam • pulse")]
        require(
            (len(moving), len(fixed), len(pulses)) == (3, 3, 48)
            and sorted(map(blade_count, moving)) == [34, 38, 42]
            and sorted(map(blade_count, fixed)) == [27, 31, 35]
            and all(o.parent == sc.objects["Steam • rotor"] for o in moving),
            "叶列或流动示踪不符",
        )
        report["energy"] = expansion()
        report["row_counts"] = {
            "rotor": sorted(map(blade_count, moving)),
            "stator": sorted(map(blade_count, fixed)),
        }
    axes = {
        "mill": {"Mill.Drum": 3.5, "Mill.Drive": -3.5 * 164 / 23},
        "steam": {"Steam • rotor": 6.0},
        "turbine": {"FT • Turbine shaft": 6.0},
    }
    axes = axes["mill" if shot == "charge" else shot]
    offset = 96 if shot == "charge" else 0
    max_drift = 0.0
    old = {}
    phases = {}
    for i in range(1, 97):
        sc.frame_set(i)
        for name, rpm in axes.items():
            axle = sc.objects[name]
            predicted = (i - 1 + offset) * math.tau * rpm / 1440
            mat = axle.matrix_world
            actual = math.atan2(mat[2][1], mat[1][1])
            phase = abs(math.remainder(actual - predicted, math.tau))
            max_drift = max(max_drift, phase)
            require(phase < 0.0001, "旋转相位偏差")
            row = phases.setdefault(name, {"first": actual, "rpm": rpm})
            row["last"] = actual
        if shot == "steam":
            for o in pulses:
                x = o.matrix_world.translation.x
                if i > 1:
                    require(0 < x - old[o.name] < 0.07, "示踪轨迹逆流或跳跃")
                old[o.name] = x
            for o in fixed:
                if i > 1:
                    require(o.matrix_world == old[o.name], "静叶位移")
                old[o.name] = o.matrix_world.copy()
    report.update(max_phase_error_radians=max_drift, axes=phases)
    return report


if __name__ == "__main__":
    root = Path(sys.argv[-1])
    data = check(root)
    with (root / "reopened.json").open("x") as target:
        json.dump(data, target, indent=2, ensure_ascii=False, allow_nan=False)
