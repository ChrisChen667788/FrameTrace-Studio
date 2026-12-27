"""Independent STEP instances and rigid transforms in mm, Z-up."""

import math, io, zipfile, struct, tempfile, re
from pathlib import Path
from ..production import need
from ..studio_ops.n034 import write_glb
from ..studio_ops.v204 import volume


def solids(path):
    from .. import cad_kernel as k

    reader = k.STEPControl_Reader()
    need(
        reader.ReadFile(str(path)) == k.IFSelect_RetDone and reader.TransferRoots() > 0,
        "不能读取 STEP",
    )
    shape = reader.OneShape()
    need(k.BRepCheck_Analyzer(shape).IsValid(), "不合法的 STEP 形体")
    exp = k.TopExp_Explorer(shape, k.TopAbs_SOLID)
    out = []
    count = 0
    while exp.More():
        s = exp.Current()
        need(
            len(out) < 48
            and volume(s) > 1e-7
            and all(abs(v) < 1e6 for v in k._bounds(s)),
            "实体数量、尺寸或体积异常",
        )
        count += sum(1 for _ in k._faces(s))
        need(count <= 5000, "曲面过多，请拆分工程")
        out.append(s)
        exp.Next()
    need(
        out and count == sum(1 for _ in k._faces(shape)), "STEP 含非实体面或未封闭壳体"
    )
    return out


def files(raw, name):
    need(len(raw) <= 16_000_000, "总计不超过 16 MB")
    if not name.lower().endswith(".zip"):
        return {name: raw}
    out = {}
    total = 0
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            for e in z.infolist():
                need(
                    not e.flag_bits & 1
                    and not e.is_dir()
                    and e.filename not in out
                    and not e.external_attr >> 16 & 0o170000 == 0o120000,
                    "拒绝加密、目录、重名或符号链接",
                )
                total += e.file_size
                need(len(out) < 48 and total <= 16_000_000, "STEP 包过大")
                out[e.filename] = z.read(e)
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
        raise ValueError("STEP 压缩包异常") from e
    return out


def read(raw, name):
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        for n, blob in files(raw, name).items():
            need(
                re.fullmatch(r"[\w .()-]{1,90}\.(?:step|stp)", n, re.I)
                and blob.lstrip().startswith(b"ISO-10303-21;"),
                "仅接受根目录标准 STEP 文件",
            )
            p = Path(tmp) / "body.step"
            p.write_bytes(blob)
            for j, s in enumerate(solids(p), 1):
                out[(n, j)] = s
    return out


def transform(shape, p):
    from OCP.gp import gp_Trsf, gp_Quaternion, gp_Vec
    from OCP.TopLoc import TopLoc_Location

    t = gp_Trsf()
    t.SetRotation(gp_Quaternion(*p["q"]))
    t.SetTranslationPart(gp_Vec(*p["xyz"]))
    return shape.Moved(TopLoc_Location(t))


def compound(shapes):
    from OCP.TopoDS import TopoDS_Compound
    from OCP.BRep import BRep_Builder

    c = TopoDS_Compound()
    b = BRep_Builder()
    b.MakeCompound(c)
    for s in shapes:
        b.Add(c, s)
    return c


def tessellate(shape):
    from .. import cad_kernel as k

    mesh = k.BRepMesh_IncrementalMesh(shape, 0.03, False, 0.13, False)
    need(mesh.IsDone(), "网格剖分错误")
    xyz = []
    faces = []
    for face, _ in k._faces(shape):
        loc = k.TopLoc_Location()
        tri = k.BRep_Tool.Triangulation_s(face, loc)
        need(tri is not None, "存在未剖分面")
        n = len(xyz)
        for j in range(1, tri.NbNodes() + 1):
            xyz.append(tri.Node(j).Transformed(loc.Transformation()).Coord())
        for j in range(1, tri.NbTriangles() + 1):
            a, b, c = [t + n - 1 for t in tri.Triangle(j).Get()]
            faces.append(
                [a, c, b] if face.Orientation() == k.TopAbs_REVERSED else [a, b, c]
            )
        need(len(faces) < 60000, "单个网格超过 6 万面")
    return dict(vertices=xyz, faces=faces)


def glb(path, meshes, nodes, b):
    """One mesh per distinct part/revision. Root converts Z-up to Y-up."""
    buf = bytearray()
    views = []
    access = []

    def pack(rows, fmt):
        j = len(views)
        off = len(buf)
        ind = fmt == "I"
        for v in rows:
            buf.extend(struct.pack("<" + fmt, *v))
        view = dict(buffer=0, byteOffset=off, byteLength=len(buf) - off)
        views.append(view)
        slot = dict(
            bufferView=j,
            componentType=5125 if ind else 5126,
            type={"3f": "VEC3", "4f": "VEC4", "f": "SCALAR", "I": "SCALAR"}[fmt],
            count=len(rows),
        )
        if not ind:
            slot.update(min=list(map(min, zip(*rows))), max=list(map(max, zip(*rows))))
        access.append(slot)
        return j

    objects = [
        dict(
            name="Z_UP_MM",
            rotation=[-math.sqrt(0.5), 0, 0, math.sqrt(0.5)],
            children=list(range(1, len(nodes) + 1)),
        )
    ]
    glmeshes = []
    for m in meshes:
        ix = pack([(v,) for f in m["faces"] for v in f], "I")
        pos = pack([[v / 1000 for v in p] for p in m["vertices"]], "3f")
        glmeshes.append(
            dict(primitives=[dict(attributes=dict(POSITION=pos), indices=ix)])
        )
    samples = []
    channels = []
    times = pack([(j / b["fps"],) for j in range(len(b["frames"]))], "f")
    for name, i in nodes.items():
        f = [a[name] for a in b["frames"]]
        t = [[v / 1000 for v in p["xyz"]] for p in f]
        q = [p["q"] for p in f]
        for key, arr, kind in [("translation", t, "3f"), ("rotation", q, "4f")]:
            channels.append(
                dict(sampler=len(samples), target=dict(node=len(objects), path=key))
            )
            samples.append(
                dict(input=times, output=pack(arr, kind), interpolation="STEP")
            )
        objects.append(dict(mesh=i, name=name, translation=t[0], rotation=q[0]))
    g = dict(
        asset=dict(version="2.0"),
        scene=0,
        scenes=[dict(nodes=[0])],
        nodes=objects,
        meshes=glmeshes,
        animations=[dict(channels=channels, samplers=samples)],
        bufferViews=views,
        accessors=access,
    )
    write_glb(path, g, bytes(buf))
