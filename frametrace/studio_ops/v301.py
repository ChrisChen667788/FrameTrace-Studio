"""Blender bridge. The only executable script is the installed worker below."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def bake(config):
    import bpy
    from mathutils import Vector
    from studio import metal, softbox

    src, folder = Path(config["src"]), Path(config["folder"])
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(src))
    (obj,) = bpy.context.selected_objects
    length = max(obj.dimensions)
    scale = 2 / length
    obj.scale = (scale,) * 3
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    sc = bpy.context.scene
    sc.unit_settings.system = "METRIC"
    sc.unit_settings.scale_length = 1 / scale
    body = config["base"]
    for mat, factor in zip(obj.data.materials, (1, 0.84, 0.6)):
        metal(
            mat,
            [c * factor for c in body],
            config["rough"],
            min(0.004, obj.dimensions.y * 0.04),
        )
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = config["samples"]
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 3
    sc.cycles.use_adaptive_sampling = True
    sc.render.use_persistent_data = True
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 4
    sc.render.resolution_x = config["width"]
    sc.render.resolution_y = config["width"] * 9 // 16
    sc.render.resolution_percentage = 100
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.fps = 24
    sc.view_settings.view_transform = "AgX"
    sc.view_settings.look = "AgX - Medium High Contrast"
    sc.world = bpy.data.worlds.new("Blue hour")
    sc.world.color = (0.088, 0.108, 0.17)
    bpy.ops.mesh.primitive_plane_add(size=115, location=(0, 0, -obj.dimensions.z / 2))
    floor = bpy.context.object
    mat = bpy.data.materials.new("Charcoal")
    if not mat.node_tree:
        mat.use_nodes = True
    shader = mat.node_tree.nodes.get("Principled BSDF")
    for k, v in [
        ("Base Color", (0.019, 0.027, 0.041, 1)),
        ("Metallic", 0.46),
        ("Roughness", 0.32),
    ]:
        shader.inputs[k].default_value = v
    floor.data.materials.append(mat)
    softbox("Key", config["key"], config["power"], (1, 0.94, 0.85), 3.2, 1.5)
    softbox("Vertical strip", (-1.5, -2.9, 0.05), 95, (0.91, 0.96, 1), 0.9, 3)
    softbox("Overhead", (0.25, 0.2, 4.1), 340, (1, 0.94, 0.88), 3.4, 1.2)
    softbox("Ice", (2.5, 2.2, 0.9), 240, (0.5, 0.78, 1), 1.1, 3.5)
    softbox("Rim", (-2.5, 1.4, 1.8), 220, (0.59, 0.8, 1), 1, 2)
    softbox("Copper strip", (2.7, -2.9, 0.77), 105, (1, 0.68, 0.4), 0.40, 3.6)
    bpy.ops.object.camera_add()
    cam = bpy.context.object
    cam.rotation_mode = "QUATERNION"
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.sensor_width = 36

    def world(p):
        return Vector((p[0], -p[2], p[1])) * (scale / 1000)

    sc.camera = cam
    sc.frame_start = 1
    sc.frame_end = len(config["track"])
    for n, f in enumerate(config["track"], 1):
        cam.location = world(f["eye"])
        look = world(f["at"]) - cam.location
        cam.rotation_quaternion = look.to_track_quat("-Z", "Y")
        cam.data.lens = f["lens"]
        cam.data.dof.focus_distance = look.length
        for k in ("location", "rotation_quaternion"):
            cam.keyframe_insert(k, frame=n)
        cam.data.keyframe_insert("lens", frame=n)
        cam.data.dof.keyframe_insert("focus_distance", frame=n)
    sc.frame_set(1)
    if config["export"]:
        # Blender can serialize the last directory of hidden file-browser areas.
        for screen in bpy.data.screens:
            for area in screen.areas:
                for space in area.spaces:
                    if space.type == "FILE_BROWSER" and space.params:
                        space.params.directory = b"//"
        sc.render.filepath = "//renders/view_"
        bpy.ops.wm.save_as_mainfile(
            filepath=str(folder / "camera.blend"), compress=True
        )
    if config["render"]:
        sc.render.filepath = str(folder / "view_")
        bpy.ops.render.render(animation=True)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    bake(json.loads(Path(sys.argv[-1]).read_text()))
else:
    from ..production import text, toggle, upload
    from .v300 import choice, digest, dump, get, number, spec, val

    palette = {
        "钛银": [0.66, 0.72, 0.79],
        "暖铜": [0.86, 0.44, 0.21],
        "枪灰": [0.24, 0.31, 0.4],
    }
    look = [
        choice("finish", "表面示意", *palette),
        number("rough", "粗糙度", 0.29, 0.15, 0.7),
    ]
    LEGACY = "原生动画工程"
    BUILD = "打包八机位工程"
    EDIT = "复开并改标签"
    CHECK = "核对交接包"
    REPAIR = "按摘要找回"

    def show(field, *modes):
        return {**field, "visibleWhen": {"key": "mode", "value": list(modes)}}

    SPEC = spec(
        "原生摄影机工程 · 八机位交接",
        "可保留原动画，或从本版环绕轨道取八个机位。交接包绑定当前修订。核对和找回仅检查文件，不启动 Blender。",
        choice("mode", "操作", LEGACY, BUILD, EDIT, CHECK, REPAIR),
        *(show(f, LEGACY, BUILD) for f in look),
        show(
            upload("archive", "本版交接包 · handoff.zip", ".zip", False)
            | {"requiredWhenVisible": True},
            EDIT,
            CHECK,
            REPAIR,
        ),
        show(
            upload("backup", "备份 ZIP · 按相同内容找回", ".zip", False)
            | {"requiredWhenVisible": True},
            REPAIR,
        ),
        show(text("label", "标签正文 · 中文需随包提供字体", "FT-001"), BUILD, EDIT),
        show(upload("font", "可选 · 标签字体", ".ttf,.otf", False), BUILD),
        show(upload("texture", "可选 · 主表面贴图（RGB）", ".png", False), BUILD),
        show(
            toggle("consent", "确认模型、字体和贴图允许随源文件在内部交接"),
            BUILD,
            EDIT,
            REPAIR,
        ),
    )

    def base(ctx, d, track):
        p = ctx.root / "model.glb"
        if (
            not ctx.report
            or not ctx.report.get("passed")
            or not p.is_file()
            or p.is_symlink()
            or p.stat().st_size > 16_000_000
        ):
            raise ValueError("请先生成本版 CAD 模型并通过几何检查")
        if (
            ctx.project.reference
            and len(ctx.project.pins) < len(ctx.project.params) - 2
        ):
            raise ValueError("请先完成图纸尺寸定位再摄影")
        raw = p.read_bytes()
        if digest(raw) != ctx.report["sha256"].get("model.glb"):
            raise ValueError("模型指纹与本版回执不符")
        if d["finish"] not in palette:
            raise ValueError("请选择已知表面")
        light = (
            (ctx.latest("v305") or {}).get("data", {})
            if (Path(__file__).parent / "v305.py").is_file()
            else {}
        )
        return {
            "track": track,
            "mesh_sha256": digest(raw),
            "finish": d["finish"],
            "base": palette[d["finish"]],
            "rough": val(d["rough"], 0.15, 0.7),
            "key": light.get("key", [-3.3, -3.6, 3]),
            "power": light.get("power", 335),
        }

    def invoke(ctx, recipe, folder, width=1280, samples=8, render=False, export=False):
        binary = (
            shutil.which("blender")
            or "/Applications/Blender.app/Contents/MacOS/Blender"
        )
        if not Path(binary).is_file():
            raise ValueError("本机未找到 Blender，轨道仍可导出")
        job = folder / "job.json"
        src = folder / "source.glb"
        shutil.copyfile(ctx.root / "model.glb", src)
        if digest(src.read_bytes()) != recipe["mesh_sha256"]:
            raise ValueError("网格在复制时发生变化")
        dump(
            folder,
            job.name,
            dict(
                **recipe,
                folder=str(folder),
                src=str(src),
                width=width,
                samples=samples,
                render=render,
                export=export,
            ),
        )
        try:
            subprocess.run(
                [
                    binary,
                    "-b",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--offline-mode",
                    "-t",
                    "4",
                    "--python-exit-code",
                    "2",
                    "-P",
                    str(Path(__file__).resolve()),
                    "--",
                    str(job),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=1800,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k
                    in {
                        "HOME",
                        "LANG",
                        "PATH",
                        "TMPDIR",
                        "USER",
                        "LC_ALL",
                        "SYSTEMROOT",
                    }
                },
            )
        except (OSError, subprocess.SubprocessError) as e:
            raise ValueError("棚拍失败或超过 30 分钟，请检查 Blender 和可用资源") from e

    def run(ctx, d):
        if d.get("mode", LEGACY) != LEGACY:
            from .. import blend_takeover

            return blend_takeover.run(ctx, d)
        recipe = base(ctx, d, get(ctx)["track"])
        with tempfile.TemporaryDirectory(dir=ctx.out) as tmp:
            invoke(ctx, recipe, Path(tmp), export=True)
            scene = Path(tmp) / "camera.blend"
            if not scene.is_file() or not scene.stat().st_size:
                raise ValueError("缺失相机工程")
            scene.replace(ctx.out / scene.name)
        dump(ctx.out, "recipe.json", recipe)
        return {"summary": "已保存原生相机、布光、材质和逐帧关键帧", "data": recipe}
