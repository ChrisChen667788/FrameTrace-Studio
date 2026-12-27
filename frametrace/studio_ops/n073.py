"""Engine-independent camera handoff. No volume probing or engine runtime."""

from .n053 import *
from .v310 import ue
import csv, zipfile

SPEC = spec(
    "跨引擎摄影清单",
    "使用对象跟焦轨道。原件右手系毫米变换为 UE 左手系厘米，另可设场景偏移。仅离线，不查找或启动引擎。",
    grid("shift", "场景偏移 cm", [0, 0, 0]),
    num("start", "序列首帧", 1001, 0, 100000, step=1),
    num("shutter", "建议快门角", 180, 1, 360),
    num("near", "建议近裁面 cm", 1, 0.1, 100),
    num("sensor", "有效传感器宽度 mm，固定 16:9", 36, 8, 72),
    kind="cad",
)


def exchange(rig, d):
    shift = v300.vec(d["shift"])
    first = whole(d["start"], 0, 100000)
    width = real(d.get("sensor", 36), 8, 72)
    rows = []
    for f in rig["track"]:
        eye, at = [ue(f[k], shift) for k in ("eye", "at")]
        x, y, z = v300.sub(at, eye)
        rows.append(
            dict(
                frame=first + f["frame"],
                x=eye[0],
                y=eye[1],
                z=eye[2],
                yaw=math.degrees(math.atan2(y, x)),
                pitch=math.degrees(math.atan2(z, math.hypot(x, y))),
                roll=0,
                focus_cm=math.dist(eye, at),
                lens_mm=f["lens"],
                sensor_mm=width,
            )
        )
    return dict(
        format="FT.Camera.2",
        offset_cm=shift,
        axes="cm=(-Z,X,Y)/10+offset",
        start=first,
        end_exclusive=first + len(rows),
        fps=24,
        cuts=[first + k for k in rig["cuts"]],
        keys=rows,
        sensor_mm=[width, width * 9 / 16],
        crop=36 / width,
        shutter_deg=real(d["shutter"], 1, 360),
        near_cm=real(d["near"], 0.1, 100),
        part=rig["part"],
        ue_verified=False,
    )


def run(ctx, d):
    r = latest(ctx, "n053")
    mesh = v301.base(ctx, defaults(v301.SPEC), r["rig"]["track"])["mesh_sha256"]
    doc = exchange(r["rig"], d) | dict(mesh=mesh, rig=r["sha256"])
    with (ctx.out / "cine-camera.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(doc["keys"][0]))
        w.writeheader()
        w.writerows(doc["keys"])
    dump(ctx, "exchange.json", doc)
    return result(
        f"{len(doc['keys'])} 个机位 · {len(doc['cuts'])} 个切点",
        warnings=["焦距使用毫米，机位与焦点用厘米。未在 UE 运行"],
        exchange=doc,
        sha256=fingerprint(doc),
    )
