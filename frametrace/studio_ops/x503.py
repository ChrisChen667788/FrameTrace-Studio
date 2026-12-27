"""Bind a candidate and tracked protection zones to a specific shot and source fingerprint."""

from . import n087
from .v500 import code, positive
from ..production import spec, text, grid, num, result, dump, need, fingerprint
from ..egress8 import inspect
import hashlib

SPEC = spec(
    "动态锁区与原位替换",
    "上传时间线镜头的原 MP4、获准候选与固定黑白遮罩。白色锁定。附加关键帧按像素插值，右边和下边不含。",
    *n087.SPEC["fields"],
    text("shot", "原镜号", "S01"),
    text("version", "渠道版本号"),
    num("cents", "实际费用分", 0, 0, 10**8, step=1),
    num("minutes", "人工分钟", 0, 0, 10**6, step=1),
    grid(
        "tracks",
        "移动保护区 · 覆盖首尾的 [帧, 左, 上, 右, 下]，帧从 0 起",
        [{"id": "指针", "keys": [[0, 8, 8, 24, 24], [23, 48, 8, 64, 24]]}],
    ),
    kind="film",
)


def run(ctx, d):
    sid = code(d["shot"])
    shot = next((s for s in ctx.project.shots if s.id == sid), None)
    need(
        shot
        and not shot.locked
        and shot.asset == hashlib.sha256(d["source"]).hexdigest() + ".mp4",
        "原片指纹与可编辑镜头不一致",
    )
    need(d["tracks"], "请指定移动保护区")
    with ctx.store.tx() as db:
        need(
            not inspect(
                db,
                [
                    hashlib.sha256(d[k]).hexdigest()
                    for k in ("source", "mask", "candidate")
                ],
                [],
            ),
            "材料已撤回或过期",
        )
    info = n087.run(ctx, d)["data"]
    need(info["fps"] == "24", "时间线使用每秒 24 帧")
    info.update(
        shot=sid,
        version=code(d["version"]),
        cents=positive(d["cents"], 10**8, 0),
        minutes=positive(d["minutes"], 10**6, 0),
        context=fingerprint(shot.model_dump(exclude={"asset"})),
        redo=[sid],
        output=hashlib.sha256((ctx.out / "overlay.mp4").read_bytes()).hexdigest(),
    )
    approval = fingerprint([ctx.pid, ctx.v, info])
    dump(ctx, "replacement.json", dict(info, approval=approval))
    return result(
        f"{sid} · {info['changed']} 帧环境变化 · 已核对 {len(d['tracks'])} 条保护轨",
        [
            dict(保护区=r["id"], 关键帧=len(r["keys"]), 起点=0, 终点=info["frames"] - 1)
            for r in d["tracks"]
        ],
        [
            "需人工复核语义和遮挡。移动保护区来自关键帧，不自动识别画面。保留项目旁白，原片内嵌声音不合入。"
        ],
        approval=approval,
        **info,
    )
