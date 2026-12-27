from ..production import *

"""Reopen native Blender animation; compare actual world axis probes frame by frame."""
import subprocess, tempfile, shutil
from .x206 import loaded
from .n038 import rotate, add

SPEC = spec(
    "Blender 原生装配烘焙",
    "用本机 Blender 生成独立网格及逐帧关键帧，重新打开 .blend，从求值场景读回原点和三根轴，按 mm 比对。",
    num("tol", "标记点允许误差 mm", 0.001, 0.00001, 0.25, step=0.00001),
    kind="cad",
)

SCRIPT = """
import bpy,json,sys
from mathutils import Vector
from pathlib import Path
src,folder,fps=sys.argv[sys.argv.index('--')+1:]
data=json.loads(Path(src).read_text())
bpy.ops.wm.read_factory_settings(use_empty=True)
s=bpy.context.scene;s.render.fps=int(fps);s.frame_start=1;s.frame_end=len(data['frames'])
s.unit_settings.system='METRIC'
meshes=[]
for j,r in enumerate(data['meshes']):
    m=bpy.data.meshes.new(f'part_{j:02}')
    m.from_pydata([[x/1000 for x in p]for p in r['vertices']],[],r['faces'])
    m.update()
    meshes.append(m)
for j,(key,i) in enumerate(data['bind'].items()):
    obj=bpy.data.objects.new(f'instance_{j:02}',meshes[i]);obj['instance_id']=key
    s.collection.objects.link(obj)
    obj.rotation_mode='QUATERNION'
    for index,frame in enumerate(data['frames'],1):
        p=frame[key];x,y,z,w=p['q']
        obj.rotation_quaternion=(w,x,y,z)
        obj.location=[u/1000 for u in p['xyz']]
        for attr in ('location','rotation_quaternion'):obj.keyframe_insert(data_path=attr,frame=index)
s.frame_set(1)
dst=str(Path(folder)/'assembly.blend')
bpy.ops.wm.save_as_mainfile(filepath=dst)
bpy.ops.wm.open_mainfile(filepath=dst,load_ui=False,use_scripts=False)
s=bpy.context.scene
markers=[];probes=[Vector(p) for p in [(0,0,0),(.01,0,0),(0,.01,0),(0,0,.01)]]
for j in range(s.frame_start,s.frame_end+1):
    s.frame_set(j);deps=bpy.context.evaluated_depsgraph_get()
    frames={}
    for obj in s.objects:
        current=obj.evaluated_get(deps).matrix_world
        frames[obj['instance_id']]=[[x*1000 for x in current@p]for p in probes]
    markers.append(frames)
(Path(folder)/'markers.json').write_text(json.dumps(dict(markers=markers,version=bpy.app.version_string,meshes=len(bpy.data.meshes),fps=s.render.fps)))
"""


def verify(rows, frames, tol):
    need(type(rows) == list and len(rows) == len(frames), "回读帧数不同")
    marks = [[0, 0, 0], [10, 0, 0], [0, 10, 0], [0, 0, 10]]
    checks = []
    for index, (obs, expected) in enumerate(zip(rows, frames), 1):
        need(type(obs) == dict and obs.keys() == expected.keys(), "实例身份不同")
        for key, points in obs.items():
            p = expected[key]
            need(
                type(points) == list
                and len(points) == 4
                and all(type(v) == list and len(v) == 3 for v in points),
                "每个实例需四个 XYZ 标记",
            )
            ref = [add(p["xyz"], rotate(p["q"], v)) for v in marks]
            deltas = [math.dist(a, [real(x) for x in b]) for a, b in zip(ref, points)]
            dirs = [[v - w for v, w in zip(pt, points[0])] for pt in points[1:]]
            align = [
                (sum(a * b for a, b in zip(rotate(p["q"], v), d)) / 100)
                for v, d in zip(marks[1:], dirs)
            ]
            x, y, z = dirs
            det = (
                sum(
                    x[i]
                    * (
                        y[(i + 1) % 3] * z[(i + 2) % 3]
                        - z[(i + 1) % 3] * y[(i + 2) % 3]
                    )
                    for i in range(3)
                )
                / 1000
            )
            checks.append(
                dict(
                    frame=index,
                    key=key,
                    determinant=det,
                    alignment=align,
                    deltas_mm=deltas,
                    mirror=det < 0,
                    axis_mismatch=min(align) < 0.95,
                    passed=det > 0 and max(deltas) <= tol,
                )
            )
    return checks


def run(ctx, d):
    a, b, m = loaded(ctx)
    path = ctx.file("x206", "geometry.json")
    need(digest(path) == m["mesh_sha256"], "装配网格已变化")
    exe = shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"
    need(
        Path(exe).is_file() and b["fps"] == int(b["fps"]), "需要本机 Blender 与整数帧率"
    )
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "bake.py"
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
                str(path.resolve()),
                str(ctx.out.resolve()),
                str(int(b["fps"])),
            ],
            capture_output=True,
            timeout=180,
        )
        need(
            p.returncode == 0 and (ctx.out / "markers.json").is_file(),
            "本机 Blender 烘焙或复开失败",
        )
    values = json.loads((ctx.out / "markers.json").read_text())
    checks = verify(values["markers"], b["frames"], real(d["tol"], 0.00001, 0.25))
    need(
        all(r["passed"] for r in checks)
        and values["meshes"] == len(m["manifest"])
        and values["fps"] == b["fps"],
        "逐帧标记、网格数或帧率与上游不符",
    )
    out = dict(
        source=m["id"],
        max_mm=max(max(r["deltas_mm"]) for r in checks),
        tolerance=d["tol"],
        frames=len(b["frames"]),
        blender=values["version"],
        instances=len(m["bind"]),
        blend_sha256=digest(ctx.out / "assembly.blend"),
        passed=True,
    )
    dump(ctx, "bake-check.json", dict(**out, checks=checks))
    return result(
        f"Blender {values['version']} · {len(checks) * 4} 个标记 · 最大偏差 {out['max_mm']:.6f} mm",
        **out,
    )
