from ..enterprise8.team import credentials, guard, ROLES, audit
from ..production import spec, result
from .v500 import stamp

SPEC = spec(
    "团队身份验证",
    "用工作区负责人离线签发的短期凭证访问受限协作工具。仅限本机可信环境。",
    *credentials(),
)


def run(ctx, d):
    with guard(ctx, d) as (db, w):
        rows = [
            dict(
                团队=w["tenant"],
                代号=w["name"],
                角色=ROLES[w["role"]],
                到期=stamp(w["until"]),
            )
        ]
        audit(db, ctx, w, "verify", {})
    return result(
        "当前修订身份验证通过",
        rows,
        ["权限仅覆盖团队协作操作，旧版工作台由本地所有者管理。"],
        role=w["role"],
    )
