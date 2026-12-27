from ..production import *

PLUGIN = "local.bars"
SPEC = spec(
    "扩展契约注册",
    "受限的内置绘图扩展。声明数据契约，不接受任意脚本、网络或磁盘访问。",
    text("plugin", "扩展 ID", PLUGIN),
    text("protocol", "接口版本", "1.0"),
    option("action", "操作", "启用", "停用"),
    grid("permissions", "允许的能力", ["plot.png"]),
)


def setup(db):
    db.execute(
        "create table if not exists studio_extension(pid text,plugin text,version text,enabled integer,permissions text,primary key(pid,plugin))"
    )


def run(ctx, d):
    need(d["plugin"] == PLUGIN and d["protocol"] == "1.0", "处理器或协议版本不受支持")
    need(d["permissions"] == ["plot.png"], "该扩展只接受单一 plot.png 权限")
    with ctx.store.tx() as db:
        setup(db)
        db.execute(
            "insert or replace into studio_extension values(?,?,?,?,?)",
            (
                ctx.pid,
                PLUGIN,
                d["protocol"],
                int(d["action"] == "启用"),
                compact(d["permissions"]),
            ),
        )
    dump(ctx, "extension.json", d)
    return result(
        PLUGIN + " · 已" + d["action"],
        [
            {
                "扩展": PLUGIN,
                "契约": d["protocol"],
                "权限": "plot.png",
                "范围": "仅本项目",
            }
        ],
        enabled=d["action"] == "启用",
    )
