from ..production import *
from ..changes8 import diff

SPEC = spec(
    "过期结果隔离",
    "对比回片所用版本与当前工程。阵列或镜头变化时撤销定位，不覆盖当前母版。",
    num("base", "提交时修订", 1, 1),
    text("target", "目标孔序号或镜号（可选）"),
    upload("media", "待核文件（可选）", "*", False),
)


def run(c, d):
    _, old = c.store.read(c.pid, d["base"])
    target = d["target"].strip()
    if target:
        if old.kind == "film":
            need(target in [s.id for s in old.shots], "该版本没有此镜头")
        else:
            need(
                target.isdigit()
                and 0 < int(target) <= (old.params or {}).get("hole_count", 0),
                "该版本没有此孔",
            )
    live, p = c.store.read(c.pid)
    changes = diff(old.model_dump(), p.model_dump())
    ok = d["base"] == c.v == live
    h = None
    if d["media"]:
        h = hashlib.sha256(d["media"]).hexdigest()
        (c.out / ("preview.bin" if ok else "quarantine.bin")).write_bytes(d["media"])
    info = dict(
        usable=ok,
        selection=target if ok else "",
        source=d["base"],
        current=live,
        sha256=h,
    )
    dump(c, "status.json", info)
    return result(
        "版本匹配 · 仅预览" if ok else "提交后有新修订 · 已隔离并清空选择",
        changes,
        **info,
    )
