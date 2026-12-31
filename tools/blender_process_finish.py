"""Blend a local photographic colour reference into an existing painted surface."""

import bpy

from frametrace.process_shot import check_finish

TYPES = {"drum": "筒体 ·", "motor": "电机 ·", "ring": "端环 ·", "yellow": "安全黄 ·"}


def apply_finish(scene, data):
    """Retain the original maps. Use observed colour only as a bounded tint."""
    check_finish(data)
    results = {}
    for category, prefix in TYPES.items():
        if category not in data:
            continue
        ref = data[category]
        matches = [
            m
            for m in bpy.data.materials
            if m.name.startswith(prefix) and m.users and m.node_tree
        ]
        if not matches:
            raise ValueError("缺少待匹配的材料 " + category)
        for mat in matches:
            tree = mat.node_tree
            bs = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
            slot = bs.inputs["Base Color"]

            def node(t, x, y, tree=tree, bs=bs, category=category):
                n = tree.nodes.new("ShaderNode" + t)
                n.location = (bs.location.x + x, bs.location.y + y)
                n.label = "FT • Photo · " + category
                return n

            wire = tree.links.new
            mix = node("MixRGB", -650, 510)
            mix.blend_type = "MULTIPLY"
            mix.inputs[0].default_value = 0.46
            mix.inputs[2].default_value = (*ref["tint_linear"], 1.0)
            if slot.is_linked:
                wire(slot.links[0].from_socket, mix.inputs[1])
            else:
                mix.inputs[1].default_value = slot.default_value[:]
            uv = node("TexCoord", -1560, 880)
            noise = node("TexNoise", -1270, 880)
            noise.inputs["Scale"].default_value = 23
            noise.inputs["Detail"].default_value = 5
            noise.inputs["Roughness"].default_value = 0.7
            wire(uv.outputs["Object"], noise.inputs[0])
            ramp = node("ValToRGB", -960, 880)
            wire(noise.outputs["Fac"], ramp.inputs[0])
            threshold = 0.255 + min(0.16, 0.65 * ref["wear"])
            depth = min(0.55, 0.13 + 3 * ref["variation"] + 0.4 * ref["wear"])
            a, b = ramp.color_ramp.elements
            a.position = threshold
            b.position = 0.55
            a.color = (*([1 - depth] * 3), 1.0)
            b.color = (1.0, 1.0, 1.0, 1.0)
            wear = node("MixRGB", -300, 680)
            wear.blend_type = "MULTIPLY"
            wear.inputs[0].default_value = 0.7
            wire(mix.outputs[0], wear.inputs[1])
            wire(ramp.outputs[0], wear.inputs[2])
            wire(wear.outputs[0], slot)
            results[category] = {
                "target_srgb": ref["srgb"],
                "tint_strength": 0.46,
                "threshold": threshold,
                "depth": depth,
            }
    if not results:
        raise ValueError("没有可用的设备面漆")
    return results
