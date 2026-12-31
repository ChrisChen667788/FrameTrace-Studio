"""Opt-in direction for the built-in examples. Model prose never supplies a metric."""

import json
import re

from .production_workshop import execute, feature

# The only text transmitted is a public, recomputed teaching example and a fixed brief.
SITUATIONS = {
    401: (
        "机械设计",
        "法兰接管。用名义外径和总高判断外廓需预留的空间。不要断言实物尺寸或装配合格。",
    ),
    411: (
        "装配测量",
        "接管两端各自实测孔径的最大值减最小值。径差越大，读数越分散。不能推断圆度、锥度、加工误差或合格性。",
    ),
    421: (
        "选矿水系统",
        "尾矿水回收后优先回用，回水抵扣需水，余下由补水填平。按这一逻辑解释流量。",
    ),
    431: (
        "电厂热力",
        "汽轮机带动转轴，抽出的蒸汽供热，两种功率分开计。不得等同于上网电量或实发电量。",
    ),
    441: (
        "设备检修",
        "前者是运行时间除以故障次数，后者是修复耗时的平均值。区分运行与停修，不能预测下一次故障。",
    ),
    511: (
        "服务产能",
        "同一批任务从启动起累计，期间没有新增。按时间顺序展示各时点完成量，不得相加。末项指当天未完成的任务。",
    ),
}


def sample(step):
    if type(step) is not int or step not in SITUATIONS:
        raise ValueError("仅支持内置演练项")
    task = feature(step)
    report, files = execute(task, task.example)
    record = json.loads(files["brief.json"])
    return record, report["result_sha256"]


def prompt(record):
    ctx = SITUATIONS[record["step"]][1]
    facts = [
        f"[{chr(65 + i)}] = {cue['label']} {cue['display']}"
        for i, cue in enumerate(record["cues"])
    ]
    return "\n".join(
        [
            "为技术负责人导演一段中文工业演示短片。仅返回一个 JSON 对象，切勿输出分析、代码块或多余字段。",
            "演练情境：" + ctx,
            *facts,
            "允许自行排序，时间序列保留原顺序。每项一次，一条文案只放一个占位符。占位符将原样替换为上方完整指标（含名称、值、单位），不能重复指标名称。",
            "每条文案展开后不超过38字符。围绕占位符，解释一个可由情境推出的具体含义。各句自然衔接，适合口播。标点只用中文逗号、顿号、句号、问号。",
            "标题用5至14个汉字，指明工程主题或提出有价值的问题。禁止增加数据、日期、数量、单位或项目名称，禁止自写数字，勿宣称认证、达标、合格或保证。画面用条形图 bars 或柱形图 columns，主题选 cyan、amber 或 jade。",
            '结构示例（按实际指标个数增减句子）{"title":"这里写标题","layout":"bars","theme":"cyan","beats":["先看[A]，这里解释含义。","再看[B]，这里解释含义。"]}',
        ]
    )


def _unique(entries):
    obj = dict(entries)
    if len(obj) != len(entries):
        raise ValueError("重复字段")
    return obj


def compile_chapter(record, raw):
    if not isinstance(raw, str) or len(raw) > 4096:
        raise ValueError("返回内容异常")
    raw = raw.strip()
    fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.DOTALL)
    obj = json.loads(fence[1] if fence else raw, object_pairs_hook=_unique)
    if type(obj) is not dict or set(obj) != {"title", "theme", "layout", "beats"}:
        raise ValueError("导演输出字段不符")
    title = obj["title"]
    if not isinstance(title, str) or not re.fullmatch("[一-鿿]{5,14}", title):
        raise ValueError("标题格式不符")
    if obj["theme"] not in ("cyan", "jade", "amber") or obj["layout"] not in (
        "bars",
        "columns",
    ):
        raise ValueError("未知布局或主题")
    cues = record["cues"]
    lines = obj["beats"]
    if type(lines) is not list or len(lines) != len(cues):
        raise ValueError("指标数量不符")
    ids = {f"[{chr(65 + i)}]": cue for i, cue in enumerate(cues)}
    beats = []
    for line in lines:
        if not isinstance(line, str) or not re.fullmatch(
            r"[一-鿿，、。？]*\[[A-Z]\][一-鿿，、。？]*[。？]", line
        ):
            raise ValueError("讲稿格式或数值引用不符")
        slot = re.search(r"\[[A-Z]\]", line)[0]
        if slot not in ids or (record["step"] == 511 and slot != next(iter(ids))):
            raise ValueError("指标重复、未知或时间顺序不符")
        cue = ids.pop(slot)
        if any(c["label"] in line for c in cues):
            raise ValueError("重复或错配指标")
        text = line.replace(slot, f"{cue['label']} {cue['display']}")
        text = re.sub(r"(?<=[A-Za-z])(?=[一-鿿])", " ", text)
        if len(text) > 38:
            raise ValueError("字幕过长")
        beats.append(
            {k: cue[k] for k in ("label", "value", "display")} | {"text": text}
        )
    prose = title + "。" + "。".join(lines)
    if re.search(
        r"认证|合格|保证|达标|承诺|投产|[零〇一二三四五六七八九十百千万亿两]+(?:件|米|毫米|千瓦|小时|吨|成|倍|升|立方|分钟|秒|个|台|套|度|处|分之)",
        prose,
    ):
        raise ValueError("讲稿出现额外数量或未经验证的承诺")
    return {
        "step": record["step"],
        "category": SITUATIONS[record["step"]][0],
        "title": title,
        "unit": record["unit"],
        "theme": obj["theme"],
        "layout": obj["layout"],
        "beats": beats,
    }


def episode_prompt(records):
    parts = [
        "你担任工业技术片导演。企业工程人员会在例会上看到这些演练样例。整片要让人听懂工程指标的用途，避免像朗读报表。各章是独立样例，不能编造它们属于同一项目。",
        "只返回 JSON 对象。顶层键为每个章节的编号字符串，值是该章的对象，严格包含 title、layout、theme、beats 四个键。各章均须出现一次。",
        "title 是五至十四个汉字的专业短标题，无标点。标题应点明这章回答的工程问题。layout 从 bars 横条、columns 立柱选一，theme 从 jade、cyan、amber 选一。根据业务和比较方式主动搭配，两种图形和三种颜色都要用，避免相邻章节同色。",
        "beats 是字符串数组，按本章事实原顺序，每个指标恰好一句，字符串内只放一个对应的 [A] 或 [B] 等占位符。每个占位符会展开成后面给出的完整指标（含名称、数值、单位），不得重复写出指标名、数值、单位。",
        "按每句五秒的中文口播写。占位符以外每句约六至十二个字，合并后尽量控制在二十二字内。用自然短句把数据用于判断，避免句式重复和空话。只用汉字、占位符及中文逗号、句号、顿号和问号，每句以句号或问号收尾。",
        "不要写先看、再看、随后、最后、这里、反映了、据此。不能添加其他数量、认证、合格承诺、猜测的故障原因或未来保证。给定情境仅供把握语义，不能将警示词写入输出。",
    ]
    for r in records:
        step = r["step"]
        parts.append(f"{step} {SITUATIONS[step][1]}")
        for i, c in enumerate(r["cues"]):
            parts.append(f"[{chr(i + 65)}] = {c['label']} {c['display']}")
    return "\n".join(parts)


def compile_episode(records, raw):
    if not isinstance(raw, str) or len(raw) > 16000:
        raise ValueError("导演稿过长")
    entries = json.loads(raw, object_pairs_hook=_unique)
    if (
        not records
        or type(entries) is not dict
        or len(entries) != len(records)
        or set(entries) != {str(s["step"]) for s in records}
    ):
        raise ValueError("章节有缺失或多余内容")
    chapters = [
        compile_chapter(
            record, json.dumps(entries[str(record["step"])], ensure_ascii=False)
        )
        for record in records
    ]
    return {"schema": "frametrace.directed.v1", "chapters": chapters}


def review_notes(video):
    """Surface editing risks separately from the deterministic value checks."""
    notes = []
    for chapter in video["chapters"]:
        step = chapter["step"]
        text = (
            chapter["title"]
            + "。"
            + "。".join(beat["text"] for beat in chapter["beats"])
        )
        if step == 431 and re.search(r"轴功(?!率)", text):
            notes.append(
                {"step": step, "note": "功和功率不能互换。这里的千瓦对应轴功率。"}
            )
        if step == 511 and any(b["value"] == 0 for b in chapter["beats"]):
            notes.append(
                {
                    "step": step,
                    "note": "口播请将积压 0 件读作积压量为零，避免与零件混淆。",
                }
            )
    for field in ("layout", "theme"):
        if (
            len(video["chapters"]) > 2
            and len({c[field] for c in video["chapters"]}) == 1
        ):
            notes.append(
                {
                    "note": "全片"
                    + ("图表" if field == "layout" else "配色")
                    + "相同，请检查视觉重复。"
                }
            )
    return {
        "chapters": len(video["chapters"]),
        "metrics": sum(len(c["beats"]) for c in video["chapters"]),
        "notes": notes,
        "requires_review": True,
        "independent_acceptance": False,
    }
