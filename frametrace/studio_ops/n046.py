"""Replayable four-track edits. Every operation is validated before persistence."""

from .n045 import *
from ..cinema_ink import stroke

SPEC = spec(
    "波纹编辑与层锁",
    "先建四轨草剪。支持插镜、调序、独立轨锁、关键帧及转场。手动表单未填写上次记录时，追加编辑至当前草剪。",
    grid("ops", "编辑指令，按顺序应用", [dict(action="锁定", id="C001")]),
    text("token", "草剪快照摘要，自动带入", "", from_op="n045", from_key="data.sha256"),
    text("head", "上次编辑记录编号（留空则追加）", ""),
    kind="film",
)

TRACKS = ("镜头", "对象", "旁白", "知识")
CHANNELS = {
    "zoom": ("镜头", 1, 3, 1),
    "panX": ("镜头", 0, 1, 0.5),
    "panY": ("镜头", 0, 1, 0.5),
    "light": ("对象", 0, 2, 1),
    "gain": ("旁白", 0, 2, 1),
}
TRANSITIONS = ("硬切", "叠化", "推移", "柔边擦除", "圆形揭示", "淡黑")
EASE = ("线性", "缓入缓出", "保持", "贝塞尔")


def controls(c, channel, frame, value, ease, handles):
    need(channel in CHANNELS and ease in EASE, "未知曲线或缓动")
    track, lo, hi, _ = CHANNELS[channel]
    need(track not in c["locks"], f"{track}轨已锁")
    frame = whole(frame, 0, c["frames"] - 1)
    points = c["keys"].get(channel, [])
    need(value is not None or any(p["frame"] == frame for p in points), "未找到关键帧")
    points = [p for p in points if p["frame"] != frame]
    if value is not None:
        need(
            isinstance(handles, list)
            and len(handles) == 4
            and all(real(h, 0, 1) >= 0 for h in handles)
            and handles[0] <= handles[2],
            "贝塞尔手柄需在 0–1 内且横坐标单调",
        )
        points.append(
            dict(frame=frame, value=real(value, lo, hi), ease=ease, handles=handles)
        )
    need(len(points) <= 96, "每条通道最多 96 个关键帧")
    if points:
        c["keys"][channel] = sorted(points, key=lambda p: p["frame"])
    else:
        c["keys"].pop(channel, None)


def curve(points, t, default):
    if not points:
        return default
    if t <= points[0]["frame"]:
        return points[0]["value"]
    for a, b in zip(points, points[1:]):
        if not a["frame"] <= t < b["frame"]:
            continue
        u = (t - a["frame"]) / (b["frame"] - a["frame"])
        if a["ease"] == "保持":
            u = 0
        elif a["ease"] == "缓入缓出":
            u = u * u * (3 - 2 * u)
        elif a["ease"] == "贝塞尔":

            def bez(s, p, q):
                return 3 * s * (1 - s) ** 2 * p + 3 * (1 - s) * s * s * q + s**3

            x1, y1, x2, y2 = a["handles"]
            left, right = 0, 1
            for _ in range(20):
                m = (left + right) / 2
                if bez(m, x1, x2) < u:
                    left = m
                else:
                    right = m
            u = bez((left + right) / 2, y1, y2)
        return a["value"] + (b["value"] - a["value"]) * u
    return points[-1]["value"]


def editable(c):
    need(not c["locked"] and not c["locks"], "镜头或单轨已锁定，时间位置受保护")


def timing(doc):
    cuts = doc["cuts"]
    doc["frames"] = schedule(cuts, doc["cap"], doc.get("seconds", 0))
    end = 0
    previous = 0
    for i, c in enumerate(cuts):
        n = c["transition"]["frames"]
        need(previous + n < c["frames"], "手柄交叠过长，请缩短转场")
        if n:
            need(i + 1 < len(cuts), "末镜没有后继，不能设置转场")
            need(not c["locked"] and not cuts[i + 1]["locked"], "转场跨越锁定镜头")
        c.update(program=end, programSample=end * 2000, handles=[previous, n])
        end += c["frames"] - n
        previous = n
    doc["programFrames"] = end


def edit(doc, ops):
    doc = copy.deepcopy(doc)
    cuts = doc["cuts"]
    for c in cuts:
        c.setdefault("locks", [])
        c.setdefault("keys", {})
        c.setdefault("memo", {})
        c.setdefault("transition", dict(kind="硬切", frames=0))
    timing(doc)
    for step, op in enumerate(seq(ops, 500)):
        key = op["id"]
        found = [i for i, c in enumerate(cuts) if c["id"] == key]
        need(found, "未找到目标镜头")
        i = found[0]
        c = cuts[i]
        act = op["action"]
        locked = {
            x["id"]: (x["start"], x["frames"], x["program"])
            for x in cuts
            if x["locked"] or x["locks"]
        }
        need(not c["locked"], "镜头已锁定，请在基础工程复核")
        if act == "锁定":
            need(not any(c["handles"]), "请先清除跨镜转场")
            c["locked"] = True
        elif act == "轨锁":
            track = op["track"]
            need(track in TRACKS and type(op["state"]) is bool, "指定有效轨道和锁状态")
            if op["state"]:
                need(track not in c["locks"], "轨道已锁定")
                c["locks"].append(track)
            else:
                need(track in c["locks"], "该轨未锁")
                c["locks"].remove(track)
        elif act == "批注":
            track = op["track"]
            need(track in TRACKS and track not in c["locks"], "未知轨道或轨道已锁")
            c["memo"][track] = expect(op["note"], 240)
        elif act == "手绘":
            need("对象" not in c["locks"], "对象轨已锁定")
            ink = c.setdefault("ink", [])
            if op["stroke"] is None:
                need(ink, "没有可移除的笔迹")
                ink.pop()
            else:
                need(len(ink) < 32, "每镜限 32 笔")
                ink.append(copy.deepcopy(stroke(op["stroke"], c["frames"])))
        elif act == "关键帧":
            controls(
                c,
                op["channel"],
                op["frame"],
                op["value"],
                op.get("ease", "线性"),
                op.get("handles", [0.33, 0, 0.67, 1]),
            )
        elif act == "转场":
            need(op["kind"] in TRANSITIONS, "不支持的转场")
            editable(c)
            need(i + 1 < len(cuts), "末镜没有转场")
            editable(cuts[i + 1])
            duration = 0 if op["kind"] == "硬切" else whole(op["frames"], 2, 48)
            c["transition"] = dict(kind=op["kind"], frames=duration)
        else:
            editable(c)
            need(not any(c["handles"]), "当前镜头有转场，请先清除转场再做结构修改")
            if act in ("修剪", "拆镜", "合镜"):
                need(not c.get("ink"), "请先移除时序笔迹")
            if act == "移动":
                pos = whole(op["position"], 1, len(cuts)) - 1
                moving = cuts.pop(i)
                need(
                    pos == 0 or not cuts[pos - 1]["transition"]["frames"],
                    "目标切点有转场",
                )
                cuts.insert(pos, moving)
            elif act == "删除":
                cuts.pop(i)
            elif act == "插镜":
                part = copy.deepcopy(c)
                part.update(id=f"{key}+{step + 1}", verified=False)
                cuts.insert(i + 1, part)
            elif act == "拆镜":
                need(not c["keys"], "先移除关键帧再拆镜，避免改变曲线")
                cut = whole(op["frame"], 1, c["frames"] - 1)
                part = copy.deepcopy(c)
                part.update(
                    offset=c["offset"] + cut,
                    frames=c["frames"] - cut,
                    id=f"{key}-{step + 1}",
                    verified=False,
                )
                c.update(frames=cut, verified=False)
                cuts.insert(i + 1, part)
            elif act == "合镜":
                need(i + 1 < len(cuts), "没有下一镜")
                b = cuts[i + 1]
                editable(b)
                need(
                    not c["keys"]
                    and not b["keys"]
                    and not b.get("ink")
                    and not any(b["handles"])
                    and c["memo"] == b["memo"],
                    "请清理曲线、转场及冲突批注",
                )
                need(
                    all(c[k] == b[k] for k in ("source", "object", "claim", "voices"))
                    and c["offset"] + c["frames"] == b["offset"],
                    "仅允许同源相邻片段合镜",
                )
                c.update(frames=c["frames"] + b["frames"], verified=False)
                cuts.pop(i + 1)
            elif act == "修剪":
                need(not c["keys"], "先移除关键帧再修剪")
                a = whole(op["in"], 0, c["frames"] - 1)
                b = whole(op["out"], a + 1, c["frames"])
                c.update(offset=c["offset"] + a, frames=b - a, verified=False)
            else:
                raise ValueError("未知剪辑指令")
        timing(doc)
        now = {x["id"]: (x["start"], x["frames"], x["program"]) for x in cuts}
        need(all(now.get(k) == v for k, v in locked.items()), "波纹影响已锁定层或镜头")
    return doc


def run(ctx, d):
    r = latest(ctx, "n045")
    need(r["sha256"] == d["token"], "草剪已变化，请重新载入")
    last = ctx.last("n046") if hasattr(ctx, "last") else None
    old = last["result"]["data"] if last else {}
    same = old.get("document", {}).get("base") == d["token"]
    head = d.get("head", "")
    if head:
        need(head == (last["rid"] if last else "-"), "另一窗口已保存剪辑，请重新载入")
    prior = old.get("ops", last["inputs"]["ops"]) if same else []
    commands = prior + d["ops"] if not head else d["ops"]
    need(commands[: len(prior)] == prior, "已有剪辑历史发生冲突")
    data = edit(r["document"], commands)
    data["base"] = d["token"]
    response = output(ctx, data)
    response["data"]["ops"] = commands
    return response
