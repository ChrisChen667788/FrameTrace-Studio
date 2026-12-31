"""Screen the tagged maintenance rotor, using mesh intersections and camera optics.

No geometry edits. This is a sampled review aid, not continuous collision detection.
"""

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _surface(obj, deps):
    evaluated = obj.evaluated_get(deps)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        return BVHTree.FromPolygons(
            [evaluated.matrix_world @ v.co for v in mesh.vertices],
            [tuple(t.vertices) for t in mesh.loop_triangles],
            all_triangles=True,
        )
    finally:
        evaluated.to_mesh_clear()


def _bounds(obj):
    coords = [obj.matrix_world @ Vector(v) for v in obj.bound_box]
    return [(min(values), max(values)) for values in zip(*coords, strict=True)]


def _overlap(a, b):
    return all(x <= v and y >= u for (x, y), (u, v) in zip(a, b, strict=True))


def optics(sc, surface):
    """Thin-lens geometric circle of confusion, for samples landing on a blade."""
    cam = sc.camera
    lens = cam.data
    distance = lens.dof.focus_distance
    origin = cam.matrix_world.translation
    rotation = cam.matrix_world.to_quaternion()
    points = lens.view_frame(scene=sc)
    axis = rotation @ Vector((0, 0, -1))
    f = lens.lens / 1000
    if (
        lens.type != "PERSP"
        or lens.dof.focus_object
        or not lens.dof.use_dof
        or distance <= f
    ):
        raise ValueError("需要透视镜头和固定焦平面")
    diameters = []
    for i in range(1, 14):
        for j in range(1, 8):
            start = points[0].lerp(points[1], j / 8)
            end = points[3].lerp(points[2], j / 8)
            point, _, _, _ = surface.ray_cast(
                origin, rotation @ start.lerp(end, i / 14).normalized()
            )
            if point is not None:
                depth = axis.dot(point - origin)
                # c / sensor width, in fractions of the output width
                diameters.append(
                    (f * f * abs(depth - distance))
                    / (
                        lens.dof.aperture_fstop
                        * depth
                        * (distance - f)
                        * lens.sensor_width
                        * 0.001
                    )
                )
    return {
        "subject_rays": len(diameters),
        "focus_m": distance,
        "sharpest_fraction": min(diameters, default=None),
        "near_focus_rays": sum(c < 0.003 for c in diameters),
    }


def inspect_rotor(sc, frames):
    axis = sc.objects["FT • Turbine shaft"]
    # Identify the blade row by original mesh topology, independent of a slot override.
    subjects = [
        o
        for o in axis.children
        if o.type == "MESH"
        and not o.hide_render
        and any(m and m.name == "blade" for m in o.data.materials)
    ]
    if len(subjects) != 1:
        raise ValueError("无法定位原生动叶组")
    obj = subjects[0]
    slot = next(i for i, m in enumerate(obj.data.materials) if m and m.name == "blade")
    mat = obj.material_slots[slot].material
    nodes = (
        [n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"]
        if mat and mat.node_tree
        else []
    )
    metal = None
    if len(nodes) == 1 and not nodes[0].inputs["Metallic"].is_linked:
        metal = nodes[0].inputs["Metallic"].default_value
    alerts = set()
    if metal is None or metal < 0.65:
        alerts.add("material_review")
    rows = []
    for frame in frames:
        sc.frame_set(frame)
        deps = bpy.context.evaluated_depsgraph_get()
        bounds = _bounds(obj)
        subject = _surface(obj, deps)
        pairs = 0
        candidates = 0
        for other in sc.objects:
            if (
                other.type != "MESH"
                or other.hide_render
                or other.parent == axis
                or other.name == "FT · Aerial perspective"
            ):
                continue
            if _overlap(bounds, _bounds(other)):
                pairs += len(subject.overlap(_surface(other, deps)))
                candidates += 1
        lens = optics(sc, subject)
        if pairs:
            alerts.add("intersection_review")
        if lens["near_focus_rays"] < 3:
            alerts.add("framing_or_focus_review")
        rows.append(
            {
                "frame": frame,
                "triangle_pairs": pairs,
                "tested_meshes": candidates,
                **lens,
            }
        )
    return {"blade_metallic": metal, "samples": rows, "inspect": sorted(alerts)}
