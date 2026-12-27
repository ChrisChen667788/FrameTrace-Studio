from ..production import *
from ..layers8 import index

SPEC = spec(
    "修订影响范围",
    "比较四层内容指纹，区分直接修改和下游复核项。",
    num("base", "基准修订", 1, 1),
)


def run(c, d):
    need(d["base"] <= c.v, "基准修订晚于当前")
    _, old = c.store.read(c.pid, d["base"])
    with c.store.tx() as db:
        a = index(db, c.pid, d["base"], old)
        b = index(db, c.pid, c.v, c.project)
    delta = {
        k
        for k in set(a["nodes"]) | set(b["nodes"])
        if a["nodes"].get(k) != b["nodes"].get(k)
    }
    todo = set(delta)
    while True:
        new = {v for k, v in a["edges"] + b["edges"] if k in todo} - todo
        if not new:
            break
        todo.update(new)
    rows = [
        dict(
            对象=k,
            处理="已移除"
            if k not in b["nodes"]
            else "直接改变"
            if k in delta
            else "联动复核"
            if k in todo
            else "可复用",
        )
        for k in sorted(set(a["nodes"]) | set(b["nodes"]))
    ]
    dump(c, "impact.json", rows)
    return result(
        f"直接改变 {len(delta)} · 联动 {len(todo - delta)}",
        rows,
        changed=sorted(delta),
        downstream=sorted(todo - delta),
    )
