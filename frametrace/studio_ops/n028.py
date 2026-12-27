from ..production import *
from .n017 import previous, slug

LAYERS = [
    dict(id=shot + "-" + layer, shot=shot, layer=layer, depends=["Cout"], locked=False)
    for shot in ["S03", "S04"]
    for layer in ["数字", "字幕", "旁白"]
]
DOCS = [
    dict(id=doc, shot="", layer=doc, depends=[n["id"] for n in LAYERS], locked=False)
    for doc in ["讲稿", "题解", "审片"]
]
SPEC = spec(
    "改稿影响与锁定检查",
    "读取受限算式的最新前后值，沿依赖图定位镜头、输出层和下游任务。可复核预演摘要，不直接修改工程。",
    grid("nodes", "输出层与前置引用", LAYERS + DOCS),
    text("confirm", "选填 · 上次预演指纹", ""),
)


def run(ctx, d):
    calc = previous(ctx, "n025")
    known = set(calc["before"])
    dirty = set(calc["changed"])
    pending = {}
    rows = []
    shots = set()
    blocks = []
    outputs = []
    for n in seq(d["nodes"], 500):
        k = slug(n["id"])
        slug(n["layer"])
        need(
            k not in pending and k not in known and type(n["locked"]) == bool,
            "重复节点或锁状态无效",
        )
        if n["shot"]:
            slug(n["shot"])
        pending[k] = n
    while pending:
        count = len(pending)
        for k, n in list(pending.items()):
            refs = {slug(name) for name in seq(n["depends"])}
            if not refs <= known:
                continue
            known.add(k)
            del pending[k]
            if not refs & dirty:
                continue
            rows.append(
                dict(
                    镜号=n["shot"] or "下游",
                    输出=n["layer"],
                    原因="、".join(sorted(refs & dirty)),
                    状态="已锁定" if n["locked"] else "待重算",
                )
            )
            dirty.add(k)
            if n["locked"]:
                blocks.append(k)
            if n["shot"]:
                shots.add(n["shot"])
            else:
                outputs.append(k)
        need(len(pending) < count, "前置引用缺失或循环")
    sig = fingerprint([ctx.pid, ctx.v, calc["signature"], d["nodes"]])
    if d["confirm"]:
        need(
            sig == d["confirm"]
            and previous(ctx, "n028")["signature"] == sig
            and not blocks,
            "预演变化、旧修订或存在锁定，请重新核对",
        )
    o = dict(
        shots=sorted(shots),
        layers=len(rows) - len(outputs),
        downstream=outputs,
        blocks=blocks,
        signature=sig,
        checked=bool(d["confirm"]),
    )
    dump(ctx, "impact.json", dict(**o, changes=rows))
    (ctx.out / "preview.txt").write_text(sig)
    return result(
        f"{len(shots)} 镜 · {o['layers']} 层 · {len(outputs)} 项下游",
        rows,
        ["先解除受影响图层锁定"] if blocks else [],
        **o,
    )
