from ..production import *
from .n017 import previous, slug
from .n028 import run as preview, SPEC as IMPACT
import zipfile

SPEC = spec(
    "逐层改稿与实物核验",
    "先完成受限算式。按依赖生成前后两份内容，逐文件核对变化与预演，锁定层只报告。输出为文字制作单。",
    grid("nodes", "输出层与依赖关系", defaults(IMPACT)["nodes"]),
)


def run(ctx, d):
    data = previous(ctx, "n025")
    plan = preview(ctx, dict(nodes=d["nodes"], confirm=""))
    dirty = set(data["changed"])
    jobs = {s["id"]: s for s in d["nodes"]}
    need(
        all(
            len(set(node["depends"])) == len(node["depends"]) for node in jobs.values()
        ),
        "重复依赖",
    )
    results = []
    for slot in ["before", "after"]:
        payload = {k: f"{k} = {val} {u}" for k, (val, u) in data[slot].items()}
        out = {}
        while len(out) < len(jobs):
            n = len(out)
            for k, j in jobs.items():
                if k in payload or not set(j["depends"]) <= payload.keys():
                    continue
                parts = [payload[r] for r in j["depends"]]
                need(sum(map(len, parts)) < 100000, "输出引用过大")
                payload[k] = f"{j['shot']} · {j['layer']}\n" + "\n".join(parts)
                out[k] = payload[k].encode()
            need(n != len(out), "依赖无法解析")
        results.append(out)
    a, b = results
    changed = {k for k in a if a[k] != b[k]}
    predicted = set()
    for _ in jobs:
        predicted.update(
            k for k, j in jobs.items() if set(j["depends"]) & (dirty | predicted)
        )
    need(predicted == changed and len(changed) == len(plan["rows"]), "预演与输出不符")
    blocked = plan["data"]["blocks"]
    rows = [
        dict(
            节点=k,
            依赖=j["depends"],
            原稿=a[k].decode()[:260],
            新稿=b[k].decode()[:260],
            状态="未变化"
            if k not in changed
            else "本层锁定"
            if k in blocked
            else "等待解锁"
            if blocked
            else "已改稿",
        )
        for k, j in jobs.items()
    ]
    if not blocked:
        with zipfile.ZipFile(ctx.out / "revision.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for k in sorted(changed):
                z.writestr(k + ".txt", b[k])
        with zipfile.ZipFile(ctx.out / "revision.zip") as z:
            need(all(z.read(k + ".txt") == b[k] for k in changed), "写入后读回不一致")
    dump(ctx, "changes.json", rows)
    return result(
        f"{len(changed)} 项变化 · " + ("暂停交接" if blocked else "已回读"),
        rows,
        changed=sorted(changed),
        blocked=blocked,
    )
