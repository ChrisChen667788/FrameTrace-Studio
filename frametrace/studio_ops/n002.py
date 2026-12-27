from ..production import *
from .v510 import route
from .n001 import parse


def classify(q, kind):
    existing, state = route(q, kind)
    if state in ("已取消", "本机未提供这项操作"):
        return existing, state
    if re.search(r"孔|hole", q, re.I):
        try:
            parse(q)
            return ["n001"], "待确认"
        except ValueError:
            pass
    if len(split(q)) <= 1 and re.search("pdf", q, re.I):
        drawing = bool(re.search(r"图纸|工程图|机械图|pdf\s*图|drawing", q, re.I))
        script = bool(re.search("讲义|讲稿|教材|lecture|handout", q, re.I))
        if drawing and script:
            return ["v201", "v104"], "用途待选"
        if drawing:
            return [
                "v201" if re.search("尺寸|标注|dimension", q, re.I) else "v200"
            ], "待确认"
        if script:
            return ["v104"], "待确认"
    return existing, state


SPEC = spec(
    "指令拆分与确认",
    "将复合请求拆为有序候选。整句否定时停止，不自动操作。",
    text("prompt", "中文或英文任务", "检查装配干涉，然后给铭牌打码"),
)
BREAK = r"(?:然后|再(?:来|把|做|给|将|帮我)?|随后|接着|同时|并且|还是|以及|或者|[；;]|[，,]\s*(?=最后|接下来|还要)|\b(?:and then|then|and also|followed by|after that|or|as well as|next(?!\s+(?:week|day|month|year|quarter|time|morning|frame|shot|page))|and(?=\s+(?:give|archive|lock|open|create|make|register|add|generate)\b))\b|顺便(?!记|标明|注明)|另外|我还需要|片尾也)"


def split(s):
    return [
        p.strip(" ，,、。")
        for p in re.split(BREAK, s, flags=re.I)
        if p.strip(" ，,、。")
    ]


def run(ctx, d):
    q = expect(d["prompt"], 250)
    keys, reason = classify(q, ctx.project.kind)
    if reason == "已取消":
        return result(reason, stopped=True)
    parts = split(q)
    need(0 < len(parts) <= 12, "请将指令分成不超过十二步")
    steps = []
    for p in parts:
        k, m = classify(p, ctx.project.kind)
        steps.append({"动作": p, "工具": " / ".join(k) or "—", "判定": m})
    dump(ctx, "proposals.json", dict(rev=ctx.v, steps=steps))
    r = result(
        f"{len(parts)} 步 · 请逐个确认" if len(parts) > 1 else reason,
        steps,
        steps=steps,
    )
    if len(parts) == 1 and reason == "待确认":
        r["route"] = keys[0]
    return r
