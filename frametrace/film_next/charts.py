"""53–55. Editable charts; each figure is derived from its visible population."""

from html import escape
from json import dumps
from math import ceil

from ..advisor.datafilm import (
    LABELS,
    check,
    choice,
    code,
    digest,
    film_scores,
    index,
    integer,
    num,
    rows,
    text,
)
from ..power_review.common import artifact, fields


def canvas(title, body, height=540):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 {height}" width="960" height="{height}">'
        '<rect width="100%" height="100%" fill="#122334"/>'
        '<g font-family="sans-serif" font-size="20" fill="#e7f2fe">'
        f'<text x="48" y="50">{escape(title)}</text>{body}</g></svg>'
    )


# Both adapters consume the same checkpoints as the preview. Never interpolate a missing sample.
_MANIM = """from manim import Scene, VMobject, Dot, VGroup, Line

class Checkpoints(Scene):
    def construct(self):
        keys = {keys!r}
        def place(x,y):
            return ((x-480)/70,(270-y)/70,0)
        graph = VGroup(Line(place(56,80),place(56,468)),Line(place(56,468),place(904,468)))
        self.add(graph)
        previous = None
        for i,(frame,x,y) in enumerate(keys):
            if y is not None:
                point = place(x,y)
                if previous is not None:
                    graph.add(Line(previous, point, color="#49dbc6"))
                graph.add(Dot(point, radius=0.037, color="#ffbd68" if i=={best} else "#49dbc6"))
                previous = point
            else:
                previous = None
            end = keys[i+1][0] if i+1<len(keys) else {frames}
            self.wait((end-frame)/{fps})
"""


def checkpoints(d):
    fields(d, "points category frames series fps format")
    style = choice(d["format"], ("svg", "manim", "hyperframes"))
    title = (
        {"validation": "验证损失", "train": "训练损失"}[d["series"]]
        + " · "
        + LABELS[d["category"]]
    )
    points = rows(d["points"], 2, 20000)
    frames = integer(d["frames"], len(points), 1_000_000)
    fps = integer(d["fps"], 1, 120)
    prev = -1
    ceiling = 0
    best = None
    for i, p in enumerate(points):
        step, y = rows(p, 2, 2)
        check(integer(step) > prev, "训练步必须严格递增")
        prev = step
        if y is not None:
            ceiling = max(ceiling, num(y))
            if best is None or y < points[best][1]:
                best = i
    check(best is not None, "无有效损失值")
    first, last = points[0][0], points[-1][0]
    previous = -1
    keys = []
    paths = []
    new = True
    gaps = 0
    marks = []
    for i, (step, y) in enumerate(points):
        ratio = (step - first) / (last - first)
        frame = min(
            frames - len(points) + i, max(previous + 1, round((frames - 1) * ratio))
        )
        previous = frame
        x = round(56 + 848 * ratio, 4)
        height = round(468 - 378 * y / (ceiling or 1), 4) if y is not None else None
        keys.append((frame, x, height))
        if y is None:
            new = True
            gaps += 1
            continue
        paths.append(("M" if new else "L") + f"{x} {height}")
        if new and (i + 1 == len(points) or points[i + 1][1] is None):
            marks.append(f'<circle cx="{x}" cy="{height}" r="3" fill="#49dbc6"/>')
        new = False
    _, bx, by = keys[best]
    body = (
        '<path d="M56 80V468H910" stroke="#7894af" fill="none"/>'
        f'<text x="54" y="507">{first}</text><text x="904" y="507" text-anchor="end">{last} 步</text>'
        f'<g id="series"><path fill="none" stroke="#49dbc6" stroke-width="3" d="{"".join(paths)}"/>'
        f'{"".join(marks)}<circle cx="{bx}" cy="{by}" r="7" fill="#ffbd68"/></g>'
    )
    svg = canvas(
        f"{title}　最低 {points[best][1]} · 第 {points[best][0]} 步　缺测 {gaps}", body
    )
    artifacts = [artifact("checkpoints.svg", "image/svg+xml", svg)]
    if style == "manim":
        artifacts.append(
            artifact(
                "checkpoints.py",
                "text/x-python",
                _MANIM.format(keys=keys, best=best, frames=frames, fps=fps),
            )
        )
    if style == "hyperframes":
        duration = frames / fps
        # Timeline is owned by the host renderer. The standalone fallback is the static SVG.
        content = f'''<div data-composition-id="checkpoints" data-start="0" data-width="960" data-height="540" data-duration="{duration}">
{svg}</div>
<script>
if (window.gsap) {{
 const tl=window.gsap.timeline({{paused:true}}), target=document.querySelector('[data-composition-id="checkpoints"] #series');
 const keys={dumps(keys)};
 for (const [frame,x] of keys) tl.set(target,{{clipPath:"inset(0 "+(960-x)+"px 0 0)"}},frame/{fps});
 tl.set(target,{{clipPath:"none"}},{duration});
 (window.__timelines ||= {{}}).checkpoints=tl;
}}
</script>'''
        artifacts.append(artifact("checkpoints.html", "text/html", content))
    return {
        "svg": svg,
        "artifacts": artifacts,
        "keys": keys,
        "gaps": gaps,
        "best": {
            "step": points[best][0],
            "value": points[best][1],
            "frame": keys[best][0],
        },
        "scope": "帧点依次为帧号、横坐标、纵坐标。损失最低点仅限所给序列。动画脚本需在对应宿主中渲染。",
    }


def matrix(d):
    fields(d, "samples edit")
    samples = d["samples"]
    old = film_scores({"samples": samples})
    patch = d["edit"]
    undo = None
    if patch is not None:
        fields(patch, "id revision correct replay")
        check(patch["revision"] == digest(samples), "样本版本过期")
        original = index(samples, hi=2000)[code(patch["id"])]
        samples = [
            {**r, "correct": patch["correct"], "replay": patch["replay"]}
            if r is original
            else r
            for r in samples
        ]
        undo = {
            "id": patch["id"],
            "revision": digest(samples),
            "correct": original["correct"],
            "replay": original["replay"],
        }
    report = film_scores({"samples": samples})
    phrases = []
    for label, k in zip(
        ("判分覆盖", "任务准确", "回放一致"),
        ("coverage", "accuracy", "agreement"),
        strict=True,
    ):
        rate = report[k]
        value = f"{rate['ratio']:.1%}" if rate["total"] else "无分母"
        phrases.append(f"{label} {rate['count']}/{rate['total']}（{value}）")
    line = "，".join(phrases)
    body = '<text x="48" y="89">✓ 正确　× 错误　? 未判</text>'
    shapes = []
    for cell in report["cells"]:
        mark = {"未判": "?", "正确": "✓", "错误": "×"}[cell["label"]]
        shapes.append(
            f'<g transform="translate({48 + 43 * cell["col"]} {114 + 43 * cell["row"]})"><title>{escape(cell["id"])} · {cell["label"]}</title><rect width="38" height="38" rx="5" fill="{cell["color"]}"/><text x="19" y="26" text-anchor="middle" fill="{("#fff" if mark == "?" else "#091928")}">{mark}</text></g>'
        )
    svg = canvas(
        line, body + "".join(shapes), max(240, 145 + 43 * ceil(len(samples) / 20))
    )
    return {
        "report": report,
        "previous": {k: old[k] for k in ("coverage", "accuracy", "agreement")},
        "revision": digest(samples),
        "samples": samples,
        "undo": undo,
        "narration": line,
        "svg": svg,
        "artifacts": [
            artifact("scores.svg", "image/svg+xml", svg),
            artifact("script.md", "text/markdown", "## 判分口径\n\n" + line + "\n"),
        ],
        "scope": "回放缺失仅从一致率分母排除。修订撤回会重算所有口径，不产生名次。",
    }


def stats(values):
    if not values:
        return None
    s = sorted(values)
    return {
        "p50": s[ceil(len(s) * 0.5) - 1],
        "p95": s[ceil(len(s) * 0.95) - 1],
        "max": s[-1],
    }


def _series(events, basis):
    # Queue is observed separately. Wall time for a parallel cohort includes gaps and failed attempts.
    first, total, queue = [], [], []
    seen = {}
    tokens = failed = truncated = retries = 0
    intervals = []
    scope = None
    for a in index(events, hi=20000).values():
        fields(a, "id request scope status queued_ms start_ms first_ms end_ms tokens")
        s = fields(a["scope"], "hardware quant workload model concurrency")
        check(scope is None or scope == s, "同一栏中混入其他工作条件")
        if scope is None:
            for k in ("hardware", "quant", "workload", "model"):
                text(s[k])
        scope = s
        integer(s["concurrency"], 1, 10000)
        start = num(a["start_ms"])
        queued = num(a["queued_ms"], 0, start)
        end = num(a["end_ms"])
        check(end - start >= 0.0001, "结束时间须晚于执行开始")
        intervals.extend(((start, 1), (end, -1)))
        key = code(a["request"])
        if key in seen:
            t, status = seen[key]
            check(t <= queued and status != "ok", "重试顺序错误或已成功")
            retries += 1
        status = choice(a["status"], ("failed", "truncated", "ok"))
        seen[key] = (end, status)
        n = integer(a["tokens"], int(status == "ok"))
        if a["first_ms"] is not None:
            num(a["first_ms"], start, end)
        else:
            check(not n and status != "ok", "缺首词时间")
        failed += status == "failed"
        truncated += status == "truncated"
        if status == "ok":
            first.append(a["first_ms"] - start)
            total.append(end - start)
            queue.append(start - queued)
            tokens += n
    check(total, "无有效请求")
    active = peak = 0
    intervals.sort()
    for _, delta in intervals:
        active += delta
        peak = max(active, peak)
    check(peak <= scope["concurrency"], "并发申报低于实际并发")
    span = intervals[-1][0] - intervals[0][0]
    if basis == "serial":
        check(scope["concurrency"] == 1, "并行任务不可按串行吞吐计算")
        duration = sum(total)
    else:
        duration = span
    return {
        "conditions": scope,
        "peak": peak,
        "events": len(events),
        "requests": len(seen),
        "valid": len(total),
        "failed": failed,
        "truncated": truncated,
        "retries": retries,
        "ttft_ms": stats(first),
        "last_ms": stats(total),
        "queue_ms": stats(queue),
        "tokens": tokens,
        "denominator_ms": duration,
        "tokens_per_second": tokens * 1000 / duration,
    }


def gauge(d):
    fields(d, "baseline stream basis")
    basis = choice(d["basis"], ("serial", "wall"))
    a, b = (_series(d[k], basis) for k in ("baseline", "stream"))
    warnings = []
    if a["conditions"] != b["conditions"]:
        warnings.append("两栏条件不同，只列观察值")
    if any(
        a[k] != b[k]
        for k in ("events", "valid", "failed", "truncated", "requests", "retries")
    ):
        warnings.append("两栏样本构成不同")
    if {r["request"] for r in d["baseline"]} != {r["request"] for r in d["stream"]}:
        warnings.append("两栏题号集合不同")
    body = []
    for i, (label, values) in enumerate((("静态基线", a), ("流式", b))):
        lines = [
            label,
            f"{values['tokens_per_second']:.2f} tokens/s",
            f"有效 {values['valid']} / {values['events']}　并发峰值 {values['peak']}",
        ]
        for k, name in (("ttft_ms", "首词"), ("last_ms", "末词"), ("queue_ms", "排队")):
            lines.append(f"{name} P95　{values[k]['p95']:.2f} ms")
        lines.append(
            f"失败 {values['failed']}　截断 {values['truncated']}　重试 {values['retries']}"
        )
        body.extend(
            f'<text x="{48 + i * 440}" y="{115 + 46 * j}">{line}</text>'
            for j, line in enumerate(lines)
        )
    body.extend(
        f'<text x="48" y="{450 + 28 * i}" fill="#ffbd68">{s}</text>'
        for i, s in enumerate(warnings)
    )
    return {
        "baseline": a,
        "stream": b,
        "warnings": warnings,
        "svg": canvas(
            "吞吐复核 · " + ("串行有效耗时" if basis == "serial" else "首发至末次完成"),
            "".join(body),
        ),
        "scope": "首词、末词自执行开始计，分位数仅含有效请求。并行吞吐使用完整执行窗口，失败与截断计时不计词元。",
    }
