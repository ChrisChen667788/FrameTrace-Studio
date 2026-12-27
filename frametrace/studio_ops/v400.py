"""Shared contracts for frame-accurate editorial review operations."""

import json, math
from html import escape
from ..package import digest


def spec(title, hint, *fields):
    return dict(title=title, hint=hint, kind="film", fields=list(fields))


def field(key, label, default, t="text", **kwargs):
    return dict(key=key, label=label, type=t, default=default, **kwargs)


def require(ok, why):
    if not ok:
        raise ValueError(why)


def number(x, a, b, whole=True):
    require(
        type(x) in (float, int)
        and a <= x <= b
        and math.isfinite(x)
        and (not whole or int(x) == x),
        f"数值须在 {a} 至 {b} 之间" + ("且为整数" if whole else ""),
    )
    return int(x) if whole else float(x)


def clean(x, n=120):
    require(
        isinstance(x, str)
        and x.strip()
        and len(x) <= n
        and not any(ord(c) < 32 for c in x),
        f"请填写不超过 {n} 字的单行内容",
    )
    return x.strip()


def dump(ctx, name, item):
    (ctx.out / name).write_text(
        json.dumps(item, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8"
    )


def report(ctx):
    r = ctx.report
    require(r and r["fps"] == 24 and r["frames"] > 0, "请先生成本版影片（24 fps）")
    return r


def checked(path, signature):
    require(
        path.is_file()
        and not path.is_symlink()
        and signature
        and digest(path) == signature,
        "本版文件缺失或指纹有变，请恢复已核实原件",
    )
    return path


def source(ctx, name="movie.mp4"):
    r = report(ctx)
    if name == "movie.mp4":
        sig = r["sha256"]
    elif name == "narration.wav":
        require(r.get("master"), "本版缺少无损母带")
        sig = r["master"]["sha256"]
    else:
        table = ctx.root / "sha256.json"
        require(table.is_file() and not table.is_symlink(), "本版缺少构建清单")
        sig = json.loads(table.read_bytes()).get(name)
    return checked(ctx.root / name, sig)


SPEC = spec(
    "教学剪辑提纲",
    "明确受众与要验证的问题，再按本版原句逐镜组织讲述动作。",
    field("goal", "学习问题", "哪条证据可以支持当前结论？"),
    field(
        "audience",
        "受众",
        "初学者",
        "select",
        options=["初学者", "工程师", "业务复核人"],
    ),
    field("roles", "各镜任务，可留空", {}, "json", help='示例 {"S01":"观察方向"}'),
)


def run(ctx, d):
    goal = clean(d["goal"])
    brief = {
        "初学者": "用自己的话复述",
        "工程师": "核对单位与约束",
        "业务复核人": "核对时效与出处",
    }
    audience = d["audience"]
    require(isinstance(audience, str) and audience in brief, "受众无效")
    tasks = d["roles"]
    shots = ctx.project.shots
    require(
        isinstance(tasks, dict) and set(tasks) <= {s.id for s in shots}, "镜号不在此版"
    )
    rows = []
    md = [f"# {escape(ctx.project.title)} · R{ctx.v}", f"{audience} · {escape(goal)}"]
    for i, s in enumerate(shots):
        action = clean(
            tasks.get(
                s.id,
                "引入问题"
                if not i
                else brief[audience]
                if i == len(shots) - 1
                else "对照原文",
            )
        )
        rows.append(
            {"镜头": s.id, "任务": action, "出处": s.source, "送读": s.narration}
        )
        md.extend(
            [
                f"## {s.id} · {escape(s.title)}",
                f"操作　{escape(action)}",
                f"> {escape(s.quote)}　{escape(s.source)}",
                f"送读　{escape(s.narration)}",
            ]
        )
    (ctx.out / "lesson.md").write_text("\n\n".join(md), encoding="utf8")
    return dict(
        summary=f"{audience} · {len(rows)} 镜教学提纲",
        rows=rows,
        data=dict(goal=goal, roles=tasks, audience=audience),
    )
