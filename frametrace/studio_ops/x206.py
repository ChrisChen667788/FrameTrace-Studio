from ..production import *
from .. import cad
from ..geometry_next.bodies import compound, solids, read, transform, tessellate, glb
from ..geometry_next.review import assembly
from .n039 import motion
from .n017 import previous
from .v204 import deliver, volume

MAP = [
    dict(part=p, rev=v, file="parts.step", solid=i + 1)
    for i, (p, v) in enumerate([("BASE", "1"), ("ARM", "2"), ("CAP", "1")])
]
SPEC = spec(
    "异构 STEP 装配与拾取",
    "先运行 n037、n038。提交单个多实体 STEP 或平铺 ZIP。按文件及实体序号 1 起绑定不同物料。文件为空仅生成示例三件套。",
    upload("source", "STEP 或 STEP ZIP", ".step,.stp,.zip", False),
    grid("mapping", "每个件号与版号的来源", MAP),
    kind="cad",
)


def example():
    from .. import cad_kernel as k
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    return [
        k._cyl(0, 0, -6, 14, 12),
        BRepPrimAPI_MakeBox(gp_Pnt(-7, -3, -2), 25, 6, 4).Shape(),
        BRepPrimAPI_MakeSphere(5).Shape(),
    ]


def run(ctx, d):
    from .. import cad_kernel as k

    a, b = motion(ctx)
    mapping = seq(d["mapping"], 48)
    with cad._LOCK:
        raw = d.get("source")
        if raw is None:
            sample = example()
            deliver(
                ctx,
                compound(sample),
                sum(map(volume, sample)),
                "parts",
                n=len(sample),
                preview=False,
            )
            raw = (ctx.out / "parts.step").read_bytes()
            name = "parts.step"
        else:
            name = d["source_name"]
        sources = read(raw, name)
        parts = []
        keys = {}
        manifest = []
        bound = set()
        for row in mapping:
            need(
                type(row) == dict
                and set(row) == {"part", "rev", "file", "solid"}
                and type(row["solid"]) == int,
                "映射缺字段",
            )
            key = expect(row["part"]), expect(row["rev"])
            ref = expect(row["file"]), row["solid"]
            need(
                key not in keys and ref in sources and ref not in bound,
                "物料或实体重复、缺失",
            )
            keys[key] = len(parts)
            bound.add(ref)
            shape = sources[ref]
            parts.append(shape)
            label = f"body-{len(parts):02}"
            rep = deliver(ctx, shape, volume(shape), label, preview=False)
            manifest.append(
                dict(
                    **row,
                    name=label + ".step",
                    sha256=rep["step_sha256"],
                    bounds=rep["bounds_mm"],
                    volume=rep["volume_mm3"],
                    surfaces=sorted(
                        {str(s.GetType()).split(".")[-1] for _, s in k._faces(shape)}
                    ),
                )
            )
        need(
            bound == set(sources)
            and set(keys) == {(o["part"], o["rev"]) for o in a["items"]},
            "实体、物料及版本必须完全覆盖",
        )
        bind = {o["id"]: keys[o["part"], o["rev"]] for o in a["items"]}
        posed = [transform(parts[i], b["frames"][0][name]) for name, i in bind.items()]
        assembly_step = deliver(
            ctx,
            compound(posed),
            sum(map(volume, posed)),
            "mixed",
            n=len(posed),
            preview=False,
        )
        meshes = [tessellate(s) for s in parts]
        need(
            sum(len(meshes[i]["faces"]) for i in bind.values()) <= 180000,
            "展示超过 18 万面",
        )
        glb(ctx.out / "mixed.glb", meshes, bind, b)
    content = dict(
        bind=bind, meshes=meshes, frames=b["frames"], focus=a["focus"], items=a["items"]
    )
    assembly(ctx, content)
    path = ctx.out / "geometry.json"
    path.write_text(compact(content))
    out = dict(
        assembly=a["id"],
        motion=b["id"],
        source_sha256=hashlib.sha256(raw).hexdigest(),
        demo=d.get("source") is None,
        manifest=manifest,
        bind=bind,
        mesh_sha256=digest(path),
        step=assembly_step,
        glb_sha256=digest(ctx.out / "mixed.glb"),
    )
    out["id"] = fingerprint(out)
    dump(ctx, "manifest.json", out)
    return result(
        f"{len(bind)} 个实例 · {len(parts)} 份独立几何 · {len(b['frames'])} 帧",
        [
            dict(
                件号=o["part"],
                版本=o["rev"],
                体积_mm3=o["volume"],
                类型=" / ".join(o["surfaces"]),
            )
            for o in manifest
        ],
        ["原文件坐标即局部坐标，未自动移除外部装配放置。请复核轴向及原点。"],
        **out,
    )


def loaded(ctx):
    a, b = motion(ctx)
    m = previous(ctx, "x206")
    need(m["assembly"] == a["id"] and m["motion"] == b["id"], "装配或驱动已有新版本")
    return a, b, m


def reopen(ctx, m):
    shapes = []
    for row in m["manifest"]:
        p = ctx.file("x206", row["name"])
        need(digest(p) == row["sha256"], "几何件已变更")
        group = solids(p)
        need(len(group) == 1, "实体数已变更")
        shapes.append(group[0])
    return {key: shapes[i] for key, i in m["bind"].items()}
