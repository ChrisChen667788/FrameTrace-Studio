"""Local shot review. Literal anchors and warnings never sign off a script."""

import re
from difflib import SequenceMatcher

# Longest units first. Never fold the case of SI prefixes or infer conversions.
_UNITS = """
% A GW GWh Hz K MHz MPa MW MWh Nm N·m Pa V W Wh
bar cm cm² cm³ dm fps g h kHz kN kPa kV kVA kW kW/K kWh
kg kg/h kg/s km m m/s m/s² m3/h mA mV mm mm² mm³ ms m² m³
m³/h m³/s r/min rpm s t t/h ° °C µm µs μm μs ‰ ℃ 万元
个 个孔 个点 亿元 件 伏特 倍 元 元/MWh 元/kWh 兆帕 兆瓦 兆瓦时 克 分 分米
分钟 千伏 千克 千帕 千瓦 千瓦时 千米 千赫兹 厘米 台 台次 吉瓦时 吨 吨每小时 周 圈
块 天 安培 小时 帕 帧 年 度 张 微秒 微米 摄氏度 日 月 次 次/秒
毫升 毫秒 毫米 百分比 百分点 秒 秒钟 米 米每秒 行 角度 赫兹 转/分 转每分钟 道 页
题 ％
"""
_UNIT = "|".join(map(re.escape, sorted(_UNITS.split(), key=len, reverse=True)))
# Strip only explicit, delimited unit instructions before splitting verbs.
# Preserve the caller's original source, task hash, exclusions and decisions.
_MODIFIER = re.compile(
    rf"(?P<prefix>^|[；;。\n]|然后|接着)[ \t]*(?:请)?以[ \t]*(?:{_UNIT})"
    rf"(?:[ \t]*[和、及][ \t]*(?:{_UNIT}))?[ \t]*为单位[ \t]*[，,:：][ \t]*",
    re.IGNORECASE,
)


def strip_unit_modifier(task: str) -> str:
    return _MODIFIER.sub(lambda m: m["prefix"], task)


# Keep timestamps intact and signs attached. A Chinese number needs a unit,
# otherwise ordinary words such as 一致 would be counted as a new fact.
_QUANTITY = re.compile(
    r"(?P<value>[+\-−±]?(?:\d{1,2}:\d{2}(?::\d{2})?|"
    r"(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?))"
    rf"(?:[ \t]*(?P<unit>{_UNIT}))?"
    rf"|(?P<zh>[负零〇一二两三四五六七八九十百千万亿点]+)[ \t]*(?P<zh_unit>{_UNIT})"
)
_RULES = {
    "方向": r"逆时针|顺时针|向[左右上下前后东西南北]|正转|反转|正向|反向|升高|降低|增[长加]|减[少小]|上升|下降|流入|流出|逆流|顺流",
    "约束": r"不低于|不高于|不超过|不少于|不大于|不小于|小于等于|大于等于|大于|小于|低于|高于|超过|至多|至少|最多|最少|约为?|±|≤|≥|>=|<=|>|<|以上|以下|以内|仅限|必须|禁止|不得|未能|不能|不允许|无需|尚未|未|不",
    "时序": r"次日|当日|昨日|当天|之前|之后|先于|晚于|收到前|收到后|完成前|完成后|已完成|待确认|已到账|已受理",
    "动作": r"开启|关闭|打开|关停|启动|切断|接通|排放|复位|停机|停稳|抬升|移除|夹紧|松开",
    "对象": r"内径|外径|孔径|孔距|厚度|入口|出口|冷侧|热侧|正确率|覆盖率|命中率|召回率|净购电|自发自用|购电敞口",
}
_MARKERS = {name: re.compile(pattern) for name, pattern in _RULES.items()}


def anchors(line: str) -> list[dict]:
    """Half-open code-point spans, relative to the untrimmed source line."""
    result = []
    for match in _QUANTITY.finditer(line):
        result.append(
            {
                "text": match.group(),
                "value": match["value"] or match["zh"],
                "unit": match["unit"] or match["zh_unit"] or "",
                "start": match.start(),
                "end": match.end(),
            }
        )
    return result


def _differences(original, proposed, label, quantitative=False):
    def key(item):
        return (item["value"], item["unit"]) if quantitative else item["text"]

    matcher = SequenceMatcher(
        None, list(map(key, original)), list(map(key, proposed)), autojunk=False
    )
    for op, i, end_i, j, end_j in matcher.get_opcodes():
        if op == "equal":
            continue
        for offset in range(max(end_i - i, end_j - j)):
            before = original[i + offset] if i + offset < end_i else None
            after = proposed[j + offset] if j + offset < end_j else None
            if not before:
                reason = "新增" + label
            elif not after:
                reason = "遗漏" + label
            elif quantitative:
                value = before["value"] != after["value"]
                unit = before["unit"] != after["unit"]
                reason = (
                    "数值和单位变化"
                    if value and unit
                    else "数值变化"
                    if value
                    else "单位变化"
                )
            else:
                reason = label + "变化"
            yield {
                "reason": reason,
                "before": before["text"] if before else "",
                "after": after["text"] if after else "",
                "sourceSpan": [before["start"], before["end"]] if before else None,
                "draftSpan": [after["start"], after["end"]] if after else None,
            }


def compare_shot(shot: dict, candidate: str) -> dict:
    """Align within a single unit. A match in a different shot is not a citation."""
    source = shot["quote"]
    quantities = list(_differences(shot["anchors"], anchors(candidate), "数值", True))
    signals = []
    for label, rule in _MARKERS.items():
        left, right = [
            [
                {"text": m.group(), "start": m.start(), "end": m.end()}
                for m in rule.finditer(text)
            ]
            for text in (source, candidate)
        ]
        signals.extend(_differences(left, right, label))
    if source.strip() and not candidate.strip() and not (quantities or signals):
        signals.append(
            {
                "reason": "遗漏整行",
                "before": source,
                "after": "",
                "sourceSpan": [0, len(source)],
                "draftSpan": None,
            }
        )
    # Even a paraphrase without changed markers may reverse a relationship.
    return {
        "line": shot["line"],
        "candidate": candidate,
        "numberMatch": not quantities,
        "issues": quantities + signals,
        "wordingChanged": candidate.strip() != source.strip(),
        "reviewRequired": True,
    }
