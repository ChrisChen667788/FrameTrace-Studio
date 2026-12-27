from ..production import *
from ..egress8 import schema

SPEC = spec(
    "下载与拒绝记录",
    "对照受众、时间和出站路径。放行仅表示服务已响应，不代表接收方保存。",
    toggle("denied", "只看受限请求", False),
)


def run(c, d):
    with c.store.tx() as db:
        schema(db)
        rows = [
            dict(x)
            for x in db.execute(
                "select id as 编号,v as 修订,object as 文件,stamp as UTC,audience as 受众,status as 判定 from outbound8 where pid=? and (not ? or status='拒绝') order by id desc limit 200",
                (c.pid, d["denied"]),
            )
        ]
    return result(f"查到 {len(rows)} 条 · 至多显示最近 200 条", rows)
