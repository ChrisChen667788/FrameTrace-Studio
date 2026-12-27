from ..production import *
from ..changes8 import diff, issue, finish
from ..projects import Project

SPEC = spec(
    "修订前后对照",
    "核对改名范围与目标摘要。编辑器保存时单独生成五分钟有效的确认。",
    text("name", "工程名称", "未命名副本"),
)


def run(c, d):
    before = c.project.model_dump()
    after = Project.model_validate(
        before | dict(title=expect(d["name"], 18))
    ).model_dump()
    changes = diff(before, after)
    h = fingerprint([c.pid, c.v, after])
    dump(c, "change.json", dict(revision=c.v, diff=changes, hash=h))
    return result(f"R{c.v} · {len(changes)} 项变化，未提交", changes, hash=h)
