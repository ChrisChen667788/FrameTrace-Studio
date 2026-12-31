"""Object-space finishing layers for a *copy* of a trusted Blender material.

Only the operator-selected photographic tint and two contrast statistics
are used. They do not measure roughness, oil coverage or metal loss.
"""

from __future__ import annotations

from .process_shot import photo_settings
from .scene_direction import _number

ROLES = ("drum", "motor", "ring", "yellow", "steel")
MARKER = "ft_surface_v1"
CHANNELS = {
    "Base Color": "NodeSocketColor",
    "Roughness": "NodeSocketFloat",
    "Metallic": "NodeSocketFloat",
    "Normal": "NodeSocketVector",
}


def recipe(role="drum", finish=None, *, wear=0.35, oil=0.25, scale=1.0):
    """Convert artistic controls and optional photo statistics to a bounded recipe.

    scale is the number of Blender units representing one metre in *object*
    space. Apply model scale before assigning a shared finish to multiple parts.
    """
    if role not in ROLES:
        raise ValueError("Unknown surface role")
    _number(wear, 0, 1)
    _number(oil, 0, 1)
    _number(scale, 0.001, 10000)
    tint, variation, dark = [1.0] * 3, 0.04, 0.012
    views = 0
    if finish is not None:
        if not isinstance(finish, dict) or not isinstance(
            finish.get("materials"), dict
        ):
            raise ValueError("Expected a local photo-finish report")
        rows = photo_settings(finish)
        if role not in rows:
            raise ValueError("No appearance reference for this specific surface")
        row = rows[role]
        views, tint = row["views"], row["tint_linear"]
        variation, dark = row["variation"], row["wear"]
    return {
        "role": role,
        "views": views,
        "source": "local-photo-proxy" if views else "procedural",
        "tint": [1.0 + 0.30 * (c - 1.0) for c in tint],
        "wear": float(wear),
        "oil": float(oil),
        # Bounded artistic responses. Dark dust does not imply oil.
        "wear_threshold": 0.56 - min(0.09, 0.55 * dark),
        "roughness_span": min(0.36, 0.15 + variation),
        "bump_distance": scale * min(0.0006, 0.00018 + 0.001 * variation),
        "frequencies": [f / scale for f in (2.5, 34, 310)],
    }


def _group(tree, data, tinted):
    """All socket values are shader-linear. Keep the two masks inspectable."""
    for name, typ in CHANNELS.items():
        for direction in ("INPUT", "OUTPUT"):
            tree.interface.new_socket(name=name, in_out=direction, socket_type=typ)
    for name in ("Wear mask", "Oil mask"):
        tree.interface.new_socket(
            name=name, in_out="OUTPUT", socket_type="NodeSocketFloat"
        )

    def node(kind, label, x, y):
        n = tree.nodes.new(kind)
        n.label = label
        n.location = x, y
        return n

    def feed(value, target):
        if isinstance(value, (int, float, tuple)):
            target.default_value = value
        else:
            tree.links.new(value, target)

    def math(op, a, b, label, x, y):
        n = node("ShaderNodeMath", label, x, y)
        n.operation = op
        feed(a, n.inputs[0])
        feed(b, n.inputs[1])
        return n.outputs[0]

    def mix(fac, a, b, label, x, y, mode="MIX"):
        n = node("ShaderNodeMixRGB", label, x, y)
        n.blend_type = mode
        for i, value in enumerate((fac, a, b)):
            feed(value, n.inputs[i])
        return n.outputs[0]

    def ramp(value, start, stop, low, high, name, x, y):
        n = node("ShaderNodeMapRange", name, x, y)
        n.clamp = True
        for i, val in enumerate((value, start, stop, low, high)):
            feed(val, n.inputs[i])
        return n.outputs[0]

    src = node("NodeGroupInput", "Original inputs", -1450, 650).outputs
    dst = node("NodeGroupOutput", "Layered surface", 1020, 450).inputs
    coord = node("ShaderNodeTexCoord", "Object space", -1690, -250).outputs["Object"]
    stretch = node("ShaderNodeVectorMath", "Oil streaks · local Z", -1440, 80)
    stretch.operation = "MULTIPLY"
    feed(coord, stretch.inputs[0])
    stretch.inputs[1].default_value = (1.5, 1.5, 0.35)

    def noise(vector, band, name, y):
        n = node("ShaderNodeTexNoise", name, -1200, y)
        feed(vector, n.inputs["Vector"])
        n.inputs["Scale"].default_value = data["frequencies"][band]
        n.inputs["Detail"].default_value = 2.0
        return n.outputs["Fac"]

    broad = noise(stretch.outputs[0], 0, "Large stains", 520)
    medium = noise(coord, 1, "Paint islands", -10)
    fine = noise(coord, 2, "Machined grain", -545)
    edge = data["wear_threshold"]
    wear = ramp(medium, edge, edge + 0.11, 0, data["wear"], "Wear", -915, 20)
    oil = ramp(broad, 0.53, 0.65, 0, data["oil"], "Oil", -915, 380)
    feed(wear, dst["Wear mask"])
    feed(oil, dst["Oil mask"])

    base = src["Base Color"]
    if data["views"] and not tinted:
        base = mix(1.0, base, (*data["tint"], 1), "Photo chroma", -650, 740, "MULTIPLY")
    paint = mix(wear, base, (0.41, 0.43, 0.44, 1), "Steel reveal", -340, 740)
    film = mix(oil, paint, (0.48, 0.34, 0.18, 1), "Oil darkening", 0, 740, "MULTIPLY")
    feed(film, dst["Base Color"])
    metal = math("MAXIMUM", src["Metallic"], wear, "Preserve metal", 460, -80)
    feed(metal, dst["Metallic"])

    # In shader space mix scalar sockets via explicit arithmetic, never via sRGB.
    span = data["roughness_span"]
    grain = ramp(fine, 0.24, 0.76, -span / 2, span / 2, "Micro relief", -890, -490)
    rough = math("ADD", src["Roughness"], grain, "Original roughness", -500, 300)
    abrasion = math("MULTIPLY", wear, 0.13, "Polish", -490, 70)
    slick = math("MULTIPLY", oil, 0.27, "Film gloss", -270, 70)
    rough = math("SUBTRACT", rough, abrasion, "Abraded finish", -225, 300)
    rough = math("SUBTRACT", rough, slick, "Wet finish", 20, 300)
    feed(ramp(rough, 0.045, 0.96, 0.045, 0.96, "Clamp", 475, 350), dst["Roughness"])
    bump = node("ShaderNodeBump", "Micro profile", 470, -430)
    bump.inputs["Distance"].default_value = data["bump_distance"]
    bump.inputs["Strength"].default_value = 0.25
    feed(fine, bump.inputs["Height"])
    feed(src["Normal"], bump.inputs["Normal"])
    feed(bump.outputs["Normal"], dst["Normal"])


def apply_surface(material, role="drum", finish=None, wear=0.35, oil=0.25, scale=1.0):
    """Return an unassigned Blender material copy. Never edit the original.

    Only direct, active Principled shaders are accepted. Existing photo nodes
    remain in place and inhibit re-tinting. Use the source to change parameters.
    """
    data = recipe(role, finish, wear=wear, oil=oil, scale=scale)
    import bpy

    if not material or not material.node_tree or MARKER in material:
        raise ValueError("Select an unlayered material with a node tree")

    def active(tree):
        out = tree.get_output_node("CYCLES")
        if not out or not out.inputs["Surface"].is_linked:
            raise ValueError("Missing Cycles surface")
        shader = out.inputs["Surface"].links[0].from_node
        if shader.type != "BSDF_PRINCIPLED" or shader.mute:
            raise ValueError("Require an active, direct Principled surface")
        return shader

    active(material.node_tree)
    roles = {
        n.label.removeprefix("FT • Photo · ")
        for n in material.node_tree.nodes
        if n.label.startswith("FT • Photo · ")
    }
    if roles and roles != {role}:
        raise ValueError("Photo role mismatch")
    result = material.copy()
    group = None
    try:
        result.name = material.name + " · Surface"
        nt = result.node_tree
        bs = active(nt)
        group = bpy.data.node_groups.new("FT Surface · " + role, "ShaderNodeTree")
        _group(group, data, bool(roles))
        layer = nt.nodes.new("ShaderNodeGroup")
        layer.node_tree = group
        layer.label = "FT Surface · " + role
        layer.location = bs.location.x - 260, bs.location.y
        layer.width = 218
        wire = nt.links.new
        for key in CHANNELS:
            socket = bs.inputs[key]
            if socket.is_linked:
                wire(socket.links[0].from_socket, layer.inputs[key])
            elif key == "Normal":
                geo = nt.nodes.new("ShaderNodeNewGeometry")
                geo.location = layer.location.x - 220, layer.location.y - 360
                wire(geo.outputs["Normal"], layer.inputs[key])
            else:
                layer.inputs[key].default_value = socket.default_value
            wire(layer.outputs[key], socket)
        result[MARKER] = "local-photo-proxy" if roles else data["source"]
        return result
    except Exception:
        bpy.data.materials.remove(result)
        if group is not None:
            bpy.data.node_groups.remove(group)
        raise
