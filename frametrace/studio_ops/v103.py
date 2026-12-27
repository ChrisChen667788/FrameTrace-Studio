from ..production import *
from .v102 import permission

SPEC = spec(
    "引用许可巡检",
    "核对修订内图纸、插片、附加原件及人工登记的来源。",
    area("additional", "额外受限原件，每行一个摘要"),
)


def audit(ctx, db, extras):
    rows = []
    keys = []
    for name in [ctx.project.reference] + [s.asset for s in ctx.project.shots]:
        if not name:
            continue
        k = name.split(".")[0]
        p = ctx.store.root / ctx.pid / "assets" / name
        rows.append(
            {
                "来源": "项目引用",
                "对象": k,
                "状态": permission(db, k)
                if p.is_file() and digest(p) == k
                else "原件缺失或已变化",
            }
        )
        keys.append(k)
    for sha in extras:
        need(re.fullmatch("[a-f0-9]{64}", sha), "请检查原件摘要")
        rows.append({"来源": "补录", "对象": sha, "状态": permission(db, sha)})
        keys.append(sha)
    last = {}
    for entry in db.execute(
        "select data from desk_notes where pid=? and v=? and type='evidence' order by id",
        (ctx.pid, ctx.v),
    ):
        r = json.loads(entry[0])
        last[(r["object"], r["source"])] = r["rights"]
    for (obj, src), right in last.items():
        rows.append({"来源": src, "对象": obj, "状态": right})
    return rows, keys


def run(ctx, d):
    with ctx.store.tx() as db:
        rows, keys = audit(
            ctx, db, [s.strip() for s in d["additional"].splitlines() if s.strip()]
        )
    count = sum(r["状态"] != "允许展示" for r in rows)
    dump(ctx, "rights.json", rows)
    return result(
        f"{len(rows)} 项登记，{count} 项受限",
        rows,
        ["未自动覆盖线下素材，需另外核查"] + (["不可提交正式交接"] if count else []),
        restricted=count,
        hashes=keys,
    )
