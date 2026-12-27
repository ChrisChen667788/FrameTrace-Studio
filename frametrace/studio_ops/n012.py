from ..production import *
from ..egress8 import permission
import os, tempfile

SPEC = spec(
    "按原件重连",
    "从本机选择原图代理或视频，按项目引用摘要验证。改名可重连，不覆盖已有文件。",
    upload("source", "候选原件", ".png,.mp4"),
    toggle("apply", "写回缺失的引用", False),
)


def run(c, d):
    h = hashlib.sha256(d["source"]).hexdigest()
    names = {x for x in [c.project.reference] + [s.asset for s in c.project.shots] if x}
    name = next((x for x in names if x[:64] == h), None)
    need(name, "摘要不匹配，文件名相同也不能替代")
    folder = c.store.root / c.pid / "assets"
    need(
        not folder.is_symlink() and folder.resolve().is_relative_to(c.store.root),
        "素材目录不安全",
    )
    p = folder / name
    with c.store.tx() as db:
        status = permission(db, h)
        existed = p.exists()
        if existed:
            need(not p.is_symlink() and digest(p) == h, "同名异件，请先人工隔离")
        elif d["apply"]:
            need(status not in ("已撤回", "已过期"), "许可受限")
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=folder) as f:
                f.write(d["source"])
                f.flush()
                os.fsync(f.fileno())
                os.link(f.name, p)
    return result(
        "原件完好" if existed else "已重连" if d["apply"] else "原件缺失，可重连",
        [dict(原件=h, 许可=status, 本机可用=p.is_file())],
    )
