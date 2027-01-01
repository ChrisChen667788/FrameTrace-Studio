"""Blender background CPU data binding. No render call, no edit or save of the source."""

import hashlib
import json
import sys
from array import array
from math import dist, isclose
from pathlib import Path

import bpy
from mathutils import Vector


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    need(path.is_file() and not path.is_symlink(), "Invalid assembly file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def signature(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def curves(obj):
    for layer in obj.animation_data.action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                yield from bag.fcurves


def preserved(sc):
    keys = {}
    cameras = [o for o in sc.objects if o.type == "CAMERA"]
    need(len(cameras) >= 6, "Missing shot cameras")
    for obj in [
        sc.objects["Mill.Drum"],
        sc.objects["Mill.Drive"],
        *cameras,
        *(o.data for o in cameras),
    ]:
        if not obj.animation_data or not obj.animation_data.action:
            continue
        rows = {}
        for c in curves(obj):
            buf = array("f", [0]) * (len(c.keyframe_points) * 2)
            c.keyframe_points.foreach_get("co", buf)
            rows[c.data_path + "." + str(c.array_index)] = hashlib.sha256(
                buf
            ).hexdigest()
        keys[obj.bl_rna.identifier + "." + obj.name] = rows
    return signature(keys)


def topology(sc):
    geoms = {}
    names = {}
    for obj in sc.objects:
        name = obj.data.name if obj.data else None
        names[obj.name] = (obj.type, name, obj.parent.name if obj.parent else None)
        if obj.type != "MESH" or name in geoms:
            continue
        mesh = obj.data
        h = hashlib.sha256()
        for group, attr, kind, n in (
            (mesh.vertices, "co", "f", 3),
            (mesh.loops, "vertex_index", "i", 1),
            (mesh.polygons, "loop_start", "i", 1),
        ):
            data = array(kind, [0]) * (len(group) * n)
            group.foreach_get(attr, data)
            h.update(data)
        geoms[name] = h.hexdigest()
    return signature([geoms, names]), len(geoms), len(names)


def assign(obj, attr, values, first, write):
    channels = [cr for cr in curves(obj) if cr.data_path == attr]
    need(
        {c.array_index for c in channels} == set(range(len(values[0])))
        and len(channels) == len(values[0]),
        "Missing channel " + obj.name,
    )
    for cr in channels:
        points = cr.keyframe_points
        need(len(points) == len(values), "Wrong channel duration " + obj.name)
        buf = array("f", [0]) * (2 * len(points))
        points.foreach_get("co", buf)
        for i, val in enumerate(values):
            need(buf[2 * i] == first + i, "Key time drift")
            if write:
                buf[2 * i + 1] = val[cr.array_index]
            else:
                need(
                    abs(buf[2 * i + 1] - val[cr.array_index]) <= 1e-5,
                    "Key readback mismatch " + obj.name,
                )
        if write:
            points.foreach_set("co", buf)
            cr.update()


def apply(sc, doc, rows, write):
    bindings = doc["binding"]
    unit = bindings["metres_per_unit"]
    need(
        sc.unit_settings.system == "METRIC"
        or (sc.unit_settings.system == "NONE" and unit == 1),
        "Need metric units",
    )
    need(isclose(sc.unit_settings.scale_length, unit, rel_tol=1e-6), "Scale mismatch")
    need(
        sc.frame_start == 1
        and sc.frame_end == 1440
        and sc.render.fps == 24
        and sc.render.fps_base == 1,
        "Wrong source clock",
    )

    def obj(k):
        target = bindings["objects"][k]["target"]
        result = sc.objects[target]
        need(
            result.type == "MESH" and not result.parent and not result.constraints,
            "Non-local object " + k,
        )
        return result

    for i in range(54):
        particle = obj(f"Grain {i:02}")
        need(
            particle.get("ft_grain") == i
            and particle.get("ft_kind") == ("ore" if i < 48 else "steel"),
            "Particle identity drift",
        )
        need(
            max(abs(s - rows[480]["particles"][i][3] / unit) for s in particle.scale)
            < 1e-5,
            "Wrong radius",
        )
        assign(
            particle,
            "location",
            [[v / unit for v in row["particles"][i][:3]] for row in rows[480:1200]],
            481,
            write,
        )
    for i in range(32):
        flow = obj(f"Flow {i:02}")
        need(flow.rotation_mode == "QUATERNION", "Wrong arrow rotation mode")
        locations, quaternions, scales = [], [], []
        prior = None
        for row in rows[960:1200]:
            vec = row["flow"][i]
            d = Vector(vec[3:])
            q = d.to_track_quat("Z", "Y")
            if prior:
                q.make_compatible(prior)
            prior = q
            locations.append([v / unit for v in vec[:3]])
            quaternions.append(tuple(q))
            scales.append((1, 1, max(1e-6, d.length) / unit))
        for key, vals in (
            ("location", locations),
            ("rotation_quaternion", quaternions),
            ("scale", scales),
        ):
            assign(flow, key, vals, 961, write)
    surface = obj("Surface 48x24")
    blocks = surface.data.shape_keys.key_blocks
    need(len(blocks) == 241 and len(surface.data.vertices) == 1152, "Surface topology")
    for row in rows[960:1200]:
        key = blocks[f"Frame {row['frame']}"]
        values = array("f", (val / unit for v in row["water"] for val in v))
        if write:
            key.data.foreach_set("co", values)
        else:
            current = array("f", [0]) * len(values)
            key.data.foreach_get("co", current)
            need(current == values, "Surface readback mismatch")
    return obj


def main(folder):
    source = folder / "source.blend"
    dest = folder / "phase-study.blend"
    receipt = folder / "readback.json"
    need(
        folder.resolve() == folder
        and not dest.exists()
        and not dest.is_symlink()
        and not receipt.exists(),
        "Independent new run required",
    )
    doc = json.loads((folder / "manifest.json").read_bytes())
    rows = json.loads((folder / "replacement.json").read_bytes())
    need(
        sha(source) == doc["source_blend_sha256"]
        and doc["schema"] == "frametrace.cg.phase.assembly.1"
        and doc["signed_off"] is doc["calibrated"] is False
        and len(rows) == 1440
        and len(doc["binding"]["objects"]) == 87
        and signature(rows) == doc["map_digest"]
        and signature(json.loads((folder / "ticks.json").read_bytes()))
        == doc["dense_digest"],
        "Wrong project pair",
    )
    bpy.ops.wm.open_mainfile(filepath=str(source), load_ui=False, use_scripts=False)
    sc = bpy.context.scene
    need(
        not bpy.data.libraries
        and sc.get("ft_source") == doc["source_sha256"]
        and sc.get("ft_map") == doc["old_map_sha256"],
        "Missing original pair",
    )
    unchanged = preserved(sc)
    before = topology(sc)
    print(
        "CPU_BIND",
        before,
        sc.unit_settings.system,
        sc.unit_settings.scale_length,
        flush=True,
    )
    apply(sc, doc, rows, True)
    sc["ft_base_source"] = doc["source_sha256"]
    sc["ft_base_map"] = doc["old_map_sha256"]
    sc["ft_source"] = doc["trial_digest"]
    sc["ft_map"] = sha(folder / "replacement.json")
    sc["ft_phase_study"] = "Experimental CPU cache only; not calibrated"
    sc.frame_set(1)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(dest), compress=True, copy=True)
    bpy.ops.wm.open_mainfile(filepath=str(dest), load_ui=False, use_scripts=False)
    sc = bpy.context.scene
    need(
        unchanged == preserved(sc)
        and before == topology(sc)
        and sc["ft_map"] == sha(folder / "replacement.json")
        and sc["ft_source"] == doc["trial_digest"],
        "Assembly topology or cache changed",
    )
    obj = apply(sc, doc, rows, False)
    checks = [
        1,
        240,
        241,
        480,
        481,
        719,
        720,
        721,
        959,
        960,
        961,
        1081,
        1200,
        1201,
        1440,
    ]
    for f in checks:
        sc.frame_set(f)
        row = rows[f - 1]
        need(
            dist(
                sc.camera.matrix_world.translation,
                [x / doc["binding"]["metres_per_unit"] for x in row["camera"][3:12:4]],
            )
            < 1e-4,
            "Camera drift " + str(f),
        )
        need(
            obj("Surface 48x24").hide_render == (not 961 <= f <= 1200), "Surface window"
        )
        for i in range(54):
            g = obj(f"Grain {i:02}")
            need(g.hide_render == (not 481 <= f <= 1200), "Solid window")
            if not g.hide_render:
                need(
                    dist(
                        g.matrix_world.translation,
                        [
                            v / doc["binding"]["metres_per_unit"]
                            for v in row["particles"][i][:3]
                        ],
                    )
                    < 1e-4,
                    "Evaluated drift",
                )
    need(sha(source) == doc["source_blend_sha256"], "Source change")
    data = {
        "camera_drive_key_signature": unchanged,
        "geometry_signature": before[0],
        "meshes": before[1],
        "objects": before[2],
        "frames_checked": checks,
        "solid_positions": 54 * 720,
        "flow_transforms": 32 * 240,
        "surface_vertices": 240 * 1152,
        "output": sha(dest),
        "signed_off": False,
        "calibrated": False,
    }
    with receipt.open("x") as stream:
        json.dump(data, stream)
    print("CPU_VERIFIED", data, flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[-1]))
