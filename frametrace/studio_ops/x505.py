"""Require full ballots and a stable manifest before unmasking."""

from ..production import spec, text, grid, result, dump, seq, need
from .v500 import code, positive
import statistics

SPEC = spec(
    "同题盲评汇总",
    "读取本修订最后一次制包。静帧按材质与构图，配音按可懂度与自然度评分。每个维度 1–5，术语或事实错误单独记录。",
    text("lock", "制包摘要", from_op="x504", from_key="data.lock"),
    grid(
        "votes",
        "至少两人、每人每样本一票，errors 为错误数",
        [
            dict(reviewer=r, id=i, primary=0, secondary=0, errors=0)
            for r in ("R1", "R2")
            for i in ("1", "2")
        ],
    ),
)


def run(ctx, d):
    parent = ctx.latest("x504")
    need(parent and parent["data"]["lock"] == d["lock"], "请核对盲评制包版本")
    source = parent["data"]["sources"]
    ballots = {}
    reviewers = set()
    for v in seq(d["votes"], 200):
        rid = code(v["reviewer"])
        k = (rid, code(v["id"]))
        need(k not in ballots and k[1] in source, "重复或者未知样本")
        reviewers.add(rid)
        ballots[k] = (
            positive(v["primary"], 5),
            positive(v["secondary"], 5),
            positive(v["errors"], lo=0),
        )
    need(
        len(reviewers) >= 2 and len(ballots) == len(reviewers) * len(source),
        "每位评审都需完成所有样本",
    )
    rows = []
    for i, r in source.items():
        a, b, c = zip(*(ballots[who, i] for who in reviewers))
        labels = (
            ["材质", "构图"]
            if parent["data"]["kind"] == "静帧"
            else ["可懂度", "自然度"]
        )
        rows.append(
            dict(
                编号=i,
                渠道=r["provider"],
                版本=r["version"],
                尝试=r["attempts"],
                失败=r["attempts"] - r["usable"],
                费用分=r["cents"],
                人工分钟=r["minutes"],
                错误票=sum(x > 0 for x in c),
                **{labels[0]: statistics.median(a), labels[1]: statistics.median(b)},
            )
        )
    dump(ctx, "comparison.json", dict(rows=rows, lock=d["lock"], votes=d["votes"]))
    return result(
        f"{len(reviewers)} 位评审 · {len(source)} 个候选",
        rows,
        ["提交的人工评分与自报成本未经过第三方背书。"],
        lock=d["lock"],
    )
