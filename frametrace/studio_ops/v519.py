from ..production import *
from ..version import VERSION
from ..workbench import checked, unpack
from html import escape

SPEC = spec(
    "版本复现与交付索引",
    "对当前项目历次工坊成果逐件回读，按实际文件和授权情况生成离线清单。",
    toggle("all", "包含此项目的历史修订", True),
)


def run(ctx, d):
    with ctx.store.tx() as db:
        history = db.execute(
            "select * from studio_run where pid=? and (v=? or ?) and op!='v519' order by seq",
            (ctx.pid, ctx.v, d["all"]),
        ).fetchall()
    rows = []
    issues = []
    items = []
    for raw in history:
        r = unpack(raw)
        files = []
        for f in r["files"]:
            try:
                checked(ctx.store, r, f["name"])
                ok = True
            except (KeyError, ValueError, OSError):
                ok = False
                issues.append(str(r["seq"]) + " · " + f["name"])
            files.append(dict(**f, verified=ok))
        rows.append(
            {
                "记录": r["seq"],
                "修订": r["v"],
                "制作版本": r["version"],
                "工具": r["op"],
                "可读件": sum(i["verified"] for i in files),
                "应有件": len(files),
            }
        )
        items.append(
            dict(
                rid=r["rid"],
                op=r["op"],
                v=r["v"],
                version=r["version"],
                files=files,
                inputs_digest=fingerprint(r["inputs"]),
            )
        )
    dump(
        ctx,
        "release-index.json",
        dict(version=VERSION, project=ctx.pid, entries=items, issues=issues),
    )
    cells = "".join(
        "<tr>"
        + "".join("<td>" + escape(str(v)) + "</td>" for v in r.values())
        + "</tr>"
        for r in rows
    )
    (ctx.out / "index.html").write_text(
        '<!doctype html><html lang="zh"><meta charset="utf-8"><title>镜证交付索引</title><style>body{max-width:900px;margin:4em auto;font:16px/1.8 system-ui}td,th{padding:7px 20px;border-bottom:1px solid #ccc}</style><h1>'
        + escape(ctx.project.title)
        + "</h1><p>本地核验 · "
        + VERSION
        + " · "
        + str(len(issues))
        + " 件待复核</p><table><tr><th>记录</th><th>修订</th><th>制作版本</th><th>工具</th><th>可读件</th><th>应有件</th></tr>"
        + cells
        + "</table></html>"
    )
    return result(
        f"{len(rows)} 条记录 · {len(issues)} 件缺失、变化或受限",
        rows[:200],
        issues[:25] if rows else ["当前尚无生产记录"],
        count=len(items),
        issues=issues,
    )
