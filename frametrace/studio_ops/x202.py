from ..production import *
from .n017 import previous, slug
from ..geometry_next.drawing import decode, demo

SPEC = spec(
    "双录复核与批注",
    "独立录入 header、outline、features。演示预填仅匹配示例。签认绑定原件哈希，任何差异都阻断重建。",
    text("candidate", "候选 ID", from_op="x201", from_key="data.id"),
    text("reviewer", "复核人代号", "check-02"),
    grid("second", "独立复录数据", decode(demo())[0]),
    upload("notes", "review.html 导出的批注", ".json", False),
    area("reason", "逐项核对依据"),
    toggle("release", "已经确认复核结果，仅准用于内部建模"),
    kind="cad",
)


def run(ctx, d):
    a = previous(ctx, "x201")
    need(
        d["candidate"] == a["id"]
        and digest(ctx.file("x201", "source.dxf")) == a["source_sha256"],
        "原件变化或候选过期",
    )
    who = slug(d["reviewer"])
    need(who.casefold() != a["operator"].casefold(), "复核人须与初录人不同")
    notes = []
    if d.get("notes"):
        obj = json.loads(d["notes"])
        need(isinstance(obj, dict) and obj.get("candidate") == a["id"], "批注版本错误")
        allowed = {h["id"] for h in a["model"]["features"]}
        for n in seq(obj.get("notes"), 100):
            need(
                type(n) == dict
                and type(n.get("features")) == list
                and all(type(f) == str and f in allowed for f in n["features"]),
                "未知孔",
            )
            notes.append(dict(features=n["features"], memo=expect(n.get("memo"))))
    diff = []

    def walk(x, y, path):
        if type(x) == type(y) == dict:
            for k in x.keys() | y.keys():
                walk(x.get(k), y.get(k), path + "/" + k)
        elif type(x) == type(y) == list and len(x) == len(y):
            for i, (p, q) in enumerate(zip(x, y)):
                walk(p, q, path + "/" + str(i))
        elif x != y or isinstance(x, bool) != isinstance(y, bool):
            diff.append(path)

    walk(a["model"], d["second"], "")
    ok = not diff and d["release"] is True
    out = dict(
        candidate=a["id"],
        source_sha256=a["source_sha256"],
        extractor=a["extractor"],
        lines=a["lines"],
        operator=a["operator"],
        reviewer=who,
        reason=expect(d["reason"], 500),
        notes=notes,
        differences=diff,
        second=fingerprint(d["second"]),
        approved=ok,
        identity="local-declaration",
    )
    out["id"] = fingerprint(out)
    dump(ctx, "signoff.json", out)
    return result(
        "复录一致 · 仅供内部建模" if ok else "待修订或签认 · 禁止建模",
        [{"差异路径": p} for p in diff],
        **out,
    )
