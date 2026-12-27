"""Recompute independent measurements, cut dependencies and entitlements."""

from ..production import spec, text, grid, seq, need, result, dump, real, fingerprint
from .v500 import code, positive
from .n097 import digest

SPEC = spec(
    "行业真值与交付差异",
    "按独立测量、受影响镜头、金融状态有效期和受众逐条验算。输入脱敏代号和证据指纹。",
    text("build", "构建包 SHA-256"),
    text("expert", "独立复核人"),
    grid(
        "mine",
        "矿山 · 特征、图纸值、实测值、公差与证据",
        [dict(id="滤扇孔数", unit="孔", target=8, actual=8, tol=0, sha="")],
    ),
    grid(
        "power",
        "电力 · 改稿前后各镜头与声音、重建记录",
        [
            dict(
                id="S1",
                old="",
                new="",
                affected=True,
                audio_seconds=6,
                seconds=6,
                rebuild="",
            )
        ],
    ),
    grid(
        "finance",
        "金融 · 生效区间、展示时点、受众、讲义和练习内容指纹",
        [
            dict(
                id="F1",
                start=0,
                end=20,
                at=5,
                role="学员",
                allowed=["学员", "讲师"],
                source="",
                display="",
                quiz="",
            )
        ],
    ),
)


def run(ctx, d):
    build = digest(d["build"])
    expert = code(d["expert"])
    rows = []
    seen = set()

    def add(k, r, passed):
        id = code(r["id"])
        need((k, id) not in seen, "重复项目")
        seen.add((k, id))
        rows.append(dict(行业=k, 条目=id, 通过=passed))

    for r in seq(d["mine"]):
        digest(r["sha"])
        unit = code(r["unit"])
        tol = real(r["tol"], 0, 1e6)
        if unit in ("孔", "个"):
            positive(r["target"])
            positive(r["actual"])
            need(tol == 0, "数量必须精确")
        add("矿山", r, abs(real(r["target"]) - real(r["actual"])) <= tol + 1e-10)
    for r in seq(d["power"]):
        need(type(r["affected"]) == bool, "标记改稿范围")
        changed = digest(r["old"]) != digest(r["new"])
        add(
            "电力",
            r,
            changed == r["affected"]
            and digest(r["rebuild"]) == r["new"]
            and abs(real(r["audio_seconds"], 0.01) - real(r["seconds"], 0.01)) <= 0.1,
        )
    for r in seq(d["finance"]):
        allowed = seq(r["allowed"], 2)
        role = code(r["role"])
        need(role in ("学员", "讲师") and set(allowed) <= {"学员", "讲师"}, "角色不符")
        same = digest(r["source"]) == digest(r["display"]) == digest(r["quiz"])
        add(
            "金融",
            r,
            role in allowed
            and same
            and real(r["start"], 0, 1e12)
            <= real(r["at"], 0, 1e12)
            < real(r["end"], 0, 1e12),
        )
    complete = (
        any(x["affected"] for x in d["power"])
        and any(not x["affected"] for x in d["power"])
        and {x["role"] for x in d["finance"]} == {"学员", "讲师"}
    )
    passed = all(x["通过"] for x in rows) and complete
    dump(
        ctx,
        "industry.json",
        dict(review=expert, rows=rows, input=fingerprint(d), coverage=complete),
    )
    return result(
        "行业记录一致" if passed else "需补未改镜头、两类受众或修复差异",
        rows,
        ["依赖输入量测和规范化内容摘要，未代替实物、媒体实读和合规复核。"],
        build=build,
        source=fingerprint(d),
        passed=passed,
    )
