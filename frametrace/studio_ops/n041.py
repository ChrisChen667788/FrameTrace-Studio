from ..production import *

from .n036 import checked
from .n034 import read_glb, write_glb
from .n017 import sha
import subprocess, tempfile, shutil

FINISH = {
    "拉丝钢": ([0.55, 0.6, 0.68, 1], 0.88, 0.31),
    "青铜": ([0.58, 0.28, 0.09, 1], 0.78, 0.29),
    "哑光蓝": ([0.045, 0.145, 0.27, 1], 0.2, 0.45),
}
SPEC = spec(
    "同机位材质对照",
    "只改 PBR 材质，复验几何与索引不变。可选本机 Blender Cycles 真实双样张。",
    option("finish", "表面", *FINISH),
    num("angle", "机位方位角 °", -45, -180, 180),
    num("elevation", "俯角 °", 35, 5, 90),
    toggle("render", "启用本机 Blender 渲染"),
)
SCRIPT = """
import bpy,sys,math,mathutils
from pathlib import Path
a,b,az,el=sys.argv[sys.argv.index('--')+1:]
az,el=map(math.radians,(float(az),float(el)))
for filename,name in [(a,'before'),(b,'after')]:
 bpy.ops.wm.read_factory_settings(use_empty=True)
 bpy.ops.import_scene.gltf(filepath=filename)
 s=bpy.context.scene
 s.render.engine='CYCLES'
 s.cycles.samples=4
 s.cycles.use_denoising=True
 s.view_settings.view_transform='AgX'
 s.render.resolution_x=720
 s.render.resolution_y=540
 s.render.resolution_percentage=100
 s.world=bpy.data.worlds.new("Soft grey")
 s.world.color=(.09,.1,.13)
 obj=next(x for x in s.objects if x.type=='MESH')
 obj.rotation_euler=(0,0,0)
 bpy.context.view_layer.update()
 center=sum((obj.matrix_world@mathutils.Vector(v) for v in obj.bound_box),mathutils.Vector())/8
 size=obj.dimensions.length
 def orient(x,unit):
  x.location=center+mathutils.Vector(unit)*size
  x.rotation_euler=(center-x.location).to_track_quat('-Z','Y').to_euler()
 bpy.ops.object.camera_add()
 cam=bpy.context.object
 s.camera=cam
 cam.data.type='ORTHO'
 cam.data.clip_start=size*.001
 cam.data.ortho_scale=size*1.44
 orient(cam,[3*math.cos(az)*math.cos(el),3*math.sin(az)*math.cos(el),3*math.sin(el)])
 for unit,pow in [((-1,-1,2),115),((1,1,1),68),((.5,-.7,.4),18)]:
  bpy.ops.object.light_add(type='AREA')
  lamp=bpy.context.object
  orient(lamp,unit)
  lamp.data.energy=pow*size**2
  lamp.data.size=1.5*size
 s.render.filepath=str(Path(b).with_name(name+'.png'))
 bpy.ops.render.render(write_still=True)
"""


def run(ctx, d):
    r, a, b = checked(ctx)
    original = ctx.file("n034", "part.glb")
    raw = original.read_bytes()
    need(sha(raw) == a["mesh"] and d["finish"] in FINISH, "材质或网格无效")
    g, blob = read_glb(raw)
    key = fingerprint({k: v for k, v in g.items() if k != "materials"})
    color, m, rough = FINISH[d["finish"]]
    for j, mat in enumerate(g["materials"]):
        mat["pbrMetallicRoughness"] = dict(
            baseColorFactor=[v * (1 - 0.12 * j) for v in color[:3]] + [1],
            metallicFactor=m,
            roughnessFactor=rough,
        )
    path = ctx.out / "finish.glb"
    write_glb(path, g, blob)
    h, z = read_glb(path.read_bytes())
    need(
        z == blob
        and key == fingerprint({k: v for k, v in h.items() if k != "materials"}),
        "几何变化",
    )
    if d["render"]:
        exe = (
            shutil.which("blender")
            or "/Applications/Blender.app/Contents/MacOS/Blender"
        )
        need(Path(exe).is_file(), "本机缺少 Blender")
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "studio.py"
            script.write_text(SCRIPT)
            p = subprocess.run(
                [
                    exe,
                    "-b",
                    "--factory-startup",
                    "--disable-autoexec",
                    "-t",
                    "4",
                    "--python-exit-code",
                    "2",
                    "-P",
                    str(script),
                    "--",
                    str(original),
                    str(path),
                    str(d["angle"]),
                    str(d["elevation"]),
                ],
                capture_output=True,
                timeout=220,
            )
            need(
                p.returncode == 0
                and all(
                    (ctx.out / f"{name}.png").is_file() for name in ("before", "after")
                ),
                "本机 Cycles 渲染失败",
            )
    out = dict(
        mesh=a["mesh"], binary=sha(blob), finish=sha(path.read_bytes()), settings=d
    )
    dump(ctx, "look.json", out)
    return result("对照渲染完成" if d["render"] else "材质样件已生成 · 几何未动", **out)
