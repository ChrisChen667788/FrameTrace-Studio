from ..enterprise8.team import credentials, guard, audit, task
from ..production import (
    spec,
    result,
    text,
    num,
    option,
    need,
    upload,
    hashlib,
    expect,
    dump,
)
from .v500 import now, code

SPEC = spec(
    "三方复核与签发",
    "制作、复审、负责人在同一修订各自核对同一份文件。新内容需要重新送审。",
    *credentials(),
    text("job", "工单", "SHOT-01"),
    num("version", "工单版本", 1, 1, 10**9, step=1),
    option("mode", "操作", "送审", "退回", "复审通过", "签发"),
    upload("item", "核对文件", ".pdf,.png,.step,.mp4,.zip,.json,.txt"),
    text("reason", "复核说明", "内部试片"),
)


def run(ctx, d):
    job = code(d["job"])
    mode = d["mode"]
    reason = expect(d["reason"])
    need(d.get("item"), "请附本次核对文件")
    h = hashlib.sha256(d["item"]).hexdigest()
    with guard(ctx, d) as (db, w):
        r = task(db, ctx, w, job)
        need(
            r and r["rev"] == ctx.v and r["version"] == d["version"], "工单缺失或旧版本"
        )
        name = w["name"]
        reviewer = r["reviewer"]
        if mode == "送审":
            need(
                r["state"] == "制作"
                and w["role"] == "maker"
                and r["holder_key"] == w["keyhash"]
                and r["until"] > now(),
                "无有效制作租约",
            )
        else:
            need(h == r["item"] and name != r["holder"], "文件变化或复核人不独立")
            if mode in ("退回", "复审通过"):
                need(
                    r["state"] == "送审" and w["role"] == "review", "需要复审人和待审稿"
                )
                reviewer = name
            else:
                need(
                    mode == "签发"
                    and r["state"] == "复审通过"
                    and w["role"] == "owner"
                    and name != reviewer,
                    "缺独立负责人或复审未通过",
                )
        receipt = dict(
            job=job,
            revision=ctx.v,
            version=r["version"] + 1,
            state=mode,
            sha256=h,
            reviewer=reviewer,
            reason=reason,
        )
        db.execute(
            "update ft8_job set until=0,version=version+1,state=?,item=?,reviewer=? where pid=? and tenant=? and job=?",
            (mode, h, reviewer, ctx.pid, w["tenant"], job),
        )
        audit(db, ctx, w, mode, receipt)
        dump(ctx, "receipt.json", receipt)
    return result(
        mode + " · 文件摘要已绑定",
        [dict(摘要=h, 版本=receipt["version"])],
        ["本地流程记录，不代表客户签署或制造批准。"],
        **receipt,
    )
