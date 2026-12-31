"""Reopen locally built assemblies in Blender. Checks transforms, not physical loads."""

import hashlib
import json
import math
import sys
from pathlib import Path


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def validate(plan):
    """Reject ambiguous ownership, missing proof references and undersampling."""
    require(plan["frames"] == 96 and plan["fps"] == 24, "装配演练需要 96 帧、24 fps")
    require(len(plan["motion"]) == 96, "相机路径不完整")
    for i, pose in enumerate(plan["motion"], 1):
        require(pose["frame"] == i, "机位帧号错序")
        for name in ("position", "target"):
            v = pose[name]
            require(
                isinstance(v, list) and len(v) == 3 and all(map(number, v)),
                "机位坐标无效",
            )
        require(
            math.dist(pose["position"], pose["target"]) > 1e-5
            and number(pose["lens"])
            and pose["lens"] > 0,
            "机位焦点或焦距无效",
        )
    rig = plan["rig"]
    owners = set()

    def register(names):
        require(isinstance(names, list) and names, "缺少零件清单")
        for name in names:
            require(
                isinstance(name, str) and name.strip() and name not in owners,
                "零件编号缺失或重复绑定",
            )
            owners.add(name)

    register(rig["fixed"])
    require(isinstance(rig["rotors"], list) and rig["rotors"], "缺少转轴")
    for rotor in rig["rotors"]:
        register([rotor["name"]])
        register(rotor["parts"])
        rpm = rotor["rpm"]
        require(
            rotor["axis"] in ("X", "Y", "Z")
            and number(rpm)
            and 0 < abs(rpm) < plan["fps"] * 30,
            "转轴或转速无效，必须小于每帧半转",
        )
    if "gear_teeth" in rig:
        teeth = rig["gear_teeth"]
        require(
            isinstance(teeth, list)
            and len(teeth) == len(rig["rotors"]) == 2
            and all(type(t) is int and t > 0 for t in teeth),
            "齿轮组定义不符",
        )
        large, small = rig["rotors"]
        require(
            large["axis"] == small["axis"]
            and math.isclose(
                large["rpm"] * teeth[0], -small["rpm"] * teeth[1], rel_tol=1e-6
            ),
            "外啮合齿数和转速比不符",
        )
    return owners


def matrix_delta(a, b):
    return max(
        abs(x - y) for i, j in zip(a, b, strict=True) for x, y in zip(i, j, strict=True)
    )


def inspect(root):
    import bpy
    from mathutils import Matrix, Vector

    project = root / "scene.blend"
    manifest = root / "assembly.json"
    for path in (project, manifest):
        require(path.is_file() and not path.is_symlink(), "需要本地普通工程文件")
    require(manifest.stat().st_size <= 8 * 1024**2, "装配清单过大")
    raw = manifest.read_bytes()
    plan = json.loads(raw)
    owners = validate(plan)
    with project.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    require(digest == plan["blend_sha256"], "工程摘要不符")
    bpy.ops.wm.open_mainfile(filepath=str(project), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    fps = plan["fps"]
    require(
        scene.frame_start == 1
        and scene.frame_end == plan["frames"]
        and scene.frame_step == 1
        and scene.render.fps == fps
        and scene.render.fps_base == 1,
        "工程时间轴不符",
    )
    rig = plan["rig"]
    objects = {name: scene.objects.get(name) for name in owners}
    require(all(objects.values()), "工程中缺少指定转轴或零件")
    for spec in rig["rotors"]:
        require(objects[spec["name"]].type == "EMPTY", "转轴需要空物体")
        require(
            all(objects[p].type in ("MESH", "CURVE", "SURFACE") for p in spec["parts"]),
            "需要实际随动零件",
        )
    first = {}
    relative = {}
    rotors = [
        {
            "name": r["name"],
            "rpm": r["rpm"],
            "axis": r["axis"],
            "parts": len(r["parts"]),
            "measured_rpm": 0,
            "max_phase_error_deg": 0,
            "max_center_drift": 0,
            "max_relative_delta": 0,
        }
        for r in rig["rotors"]
    ]
    travel = peak_speed = peak_accel = peak_angle = peak_zoom = 0
    previous = {}
    focus_error = position_error = aim_error = lens_error = fixed_error = 0
    last = None
    velocity = None
    for i, pose in enumerate(plan["motion"], 1):
        scene.frame_set(i)
        depsgraph = bpy.context.evaluated_depsgraph_get()
        matrices = {
            k: v.evaluated_get(depsgraph).matrix_world.copy()
            for k, v in objects.items()
        }
        if i == 1:
            first = matrices
        for name in rig["fixed"]:
            d = matrix_delta(matrices[name], first[name])
            require(d <= 2e-4, f"第 {i} 帧固定件发生变换")
            fixed_error = max(fixed_error, d)
        for r, stats in zip(rig["rotors"], rotors, strict=True):
            key = r["name"]
            mat = matrices[key]
            start = first[key]
            drift = (mat.translation - start.translation).length
            require(drift <= 2e-4, f"第 {i} 帧轴心漂移")
            stats["max_center_drift"] = max(stats["max_center_drift"], drift)
            angle = math.tau * r["rpm"] * (i - 1) / (60 * fps)
            ideal = start @ Matrix.Rotation(angle, 4, r["axis"])
            require(
                matrix_delta(mat, ideal) <= 2e-4, f"第 {i} 帧转轴方向、相位或转速不符"
            )
            # atan2 remains accurate for small errors where acos(dot) loses precision.
            delta = ideal.inverted() @ mat
            a = ("X", "Y", "Z").index(r["axis"])
            b, c = (a + 1) % 3, (a + 2) % 3
            if i > 1:
                step = previous[key].inverted() @ mat
                signed = math.atan2(step[c][b], step[b][b])
                stats["measured_rpm"] += (
                    signed * (60 * fps) / (math.tau * (plan["frames"] - 1))
                )
            previous[key] = mat
            error = abs(math.degrees(math.atan2(delta[c][b], delta[b][b])))
            require(error < 0.01, f"第 {i} 帧相位偏差过大")
            stats["max_phase_error_deg"] = max(stats["max_phase_error_deg"], error)
            inv = mat.inverted()
            for part in r["parts"]:
                local = inv @ matrices[part]
                if i == 1:
                    relative[part] = local
                d = matrix_delta(local, relative[part])
                require(d <= 2e-4, f"第 {i} 帧随动件相对转轴滑移")
                stats["max_relative_delta"] = max(stats["max_relative_delta"], d)
        cam = scene.camera.evaluated_get(depsgraph)
        require(cam.data.type == "PERSP", "需要透视摄影机")
        center = cam.matrix_world.translation.copy()
        orientation = cam.matrix_world.to_quaternion()
        lens = cam.data.lens
        ray = orientation @ Vector((0, 0, -1))
        aim = (Vector(pose["target"]) - center).normalized()
        err = math.degrees(math.atan2(ray.cross(aim).length, ray.dot(aim)))
        dp = math.dist(center, pose["position"])
        dl = abs(lens - pose["lens"])
        require(dp <= 2e-4 and dl <= 1e-3 and err < 0.01, f"第 {i} 帧摄影机偏离导演稿")
        if "distance" in pose:
            dist = math.dist(center, pose["target"])
            dof = cam.data.dof
            require(
                dof.use_dof
                and dof.focus_object is None
                and number(pose["distance"])
                and abs(pose["distance"] - dist) <= 2e-4
                and abs(dof.focus_distance - dist) <= 2e-4,
                f"第 {i} 帧焦平面偏离目标",
            )
            focus_error = max(focus_error, abs(dof.focus_distance - dist))
        position_error = max(position_error, dp)
        lens_error = max(lens_error, dl)
        aim_error = max(aim_error, err)
        if last:
            origin, rot, focal = last
            displacement = center - origin
            travel += displacement.length
            v = displacement * fps
            if velocity is not None:
                peak_accel = max(peak_accel, (v - velocity).length * fps)
            velocity = v
            peak_speed = max(peak_speed, v.length)
            q = rot.rotation_difference(orientation)
            degrees = math.degrees(2 * math.atan2(math.hypot(q.x, q.y, q.z), abs(q.w)))
            peak_angle = max(peak_angle, degrees * fps)
            peak_zoom = max(peak_zoom, abs(lens - focal) * fps)
        last = center, orientation, lens
    require(
        travel > 1e-4
        and peak_speed <= 0.08 * fps * travel
        and peak_angle <= 5 * fps
        and peak_zoom <= fps,
        "摄像机未移动或出现不连续的位移、角度或焦距变化",
    )
    return {
        "scope": "reopened_rigid_transforms_only",
        "blend_sha256": digest,
        "manifest_sha256": hashlib.sha256(raw).hexdigest(),
        "frames": len(plan["motion"]),
        "fps": fps,
        "rotors": rotors,
        "fixed": len(rig["fixed"]),
        "max_fixed_delta": fixed_error,
        "camera": {
            "travel": travel,
            "peak_speed": peak_speed,
            "peak_acceleration": peak_accel,
            "peak_rotation_deg_s": peak_angle,
            "peak_lens_mm_s": peak_zoom,
            "max_focus_distance_error": focus_error
            if any("distance" in p for p in plan["motion"])
            else None,
            "max_position_error": position_error,
            "max_aim_error_deg": aim_error,
            "max_focal_error_mm": lens_error,
        },
    }


if __name__ == "__main__":
    (folder,) = sys.argv[sys.argv.index("--") + 1 :]
    root = Path(folder)
    output = json.dumps(inspect(root), allow_nan=False, ensure_ascii=False, indent=2)
    with (root / "check.json").open("x", encoding="utf-8") as stream:
        stream.write(output + "\n")
    print(output)
