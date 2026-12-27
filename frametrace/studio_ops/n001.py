from ..production import *
import unicodedata
from .. import cad

SPEC = spec(
    "先选对象，再改尺寸",
    "只会生成候选。区分孔的序号与数量，提供定位角及参数约束。",
    text("command", "输入指令", "选第八孔"),
    num("zero", "孔 1 起始角 °", 0, -360, 360),
    kind="cad",
)


def integer(s):
    if s.isdecimal():
        return int(s)
    if s == "两":
        return 2
    digits = "零一二三四五六七八九"
    if "十" not in s:
        need(len(s) == 1, "请用十进制序号")
        return digits.index(s)
    a, _, b = s.partition("十")
    need(len(a) < 2 and len(b) < 2 and "十" not in b, "序号不清楚")
    return (digits.index(a) if a else 1) * 10 + (digits.index(b) if b else 0)


def parse(q):
    q = unicodedata.normalize("NFKC", expect(q)).lower().strip(" !?。！？")
    n = r"(\d{1,3}|[零一二三四五六七八九十两]{1,3})"
    for p, verb in [
        (
            r"(?:请)?(?:选中?|定位|高亮|查看|找到|选择)\s*第\s*"
            + n
            + r"\s*个?(?:安装)?孔",
            "select",
        ),
        (
            r"(?:select|highlight|locate)\s+(?:hole\s*#?\s*)?"
            + n
            + r"(?:(?:st|nd|rd|th)?\s+hole)?",
            "select",
        ),
        (
            r"(?:请)?(?:将|把)?(?:安装)?(?:孔数|孔的数量|孔数量)?(?:改成|设为|改为|调整为|变为)\s*"
            + n
            + r"\s*个?孔?",
            "set",
        ),
        (
            r"(?:set|change)\s+(?:the )?(?:hole count\s+)?(?:to )?"
            + n
            + r"(?: holes?)?",
            "set",
        ),
    ]:
        m = re.fullmatch(p, q)
        if m:
            return verb, integer(m.group(1))
    raise ValueError("请输入单个明确动作，例如“选第八孔”或“孔数改成六孔”")


def run(ctx, d):
    p = ctx.project.params
    need(p.get("kind") == "flange", "请使用带圆周孔阵列的法兰")
    action, i = parse(d["command"])
    n = p["hole_count"]
    if action == "select":
        need(1 <= i <= n, "该孔不存在")
        a = (d["zero"] + 360 * (i - 1) / n) % 360
        data = dict(index=i, angle=a, action=action, revision=ctx.v)
        r = result(
            f"定位第 {i} 孔 · {a:g}°，不修改尺寸",
            [{"孔号": i, "方位 °": a, "现有孔数": n}],
            **data,
        )
    else:
        after = p | dict(hole_count=i)
        cad.validate(after)
        data = dict(action=action, revision=ctx.v, before=n, after=i, changed=i != n)
        r = result(
            f"孔数 {n} → {i} · 未写入模型",
            [{"字段": "孔数", "原值": n, "候选": i, "需复核": "间距与定位"}],
            **data,
        )
    dump(ctx, "intent.json", data)
    return r
