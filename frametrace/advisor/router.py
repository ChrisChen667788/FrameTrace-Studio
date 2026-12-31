"""Explainable, local task routing. A score ranks matches, it is not a probability."""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from importlib import import_module

from ..production import fingerprint, need
from .catalog import DOMAINS, manifest, registry, validate_object
from .concepts import (
    GROUPS,
    PATTERNS,
    build_terms,
    focus,
    may_recover,
    pair,
    term_evidence,
)

FIELDS = {
    "plant": "萤石 矿山 矿浆 矿业 选矿 滤扇 过滤机 旋流器 机械 设备 工业 图纸 矿石 三维 网格 mesh cad blender",
    "power": "电力 电网 发电 电厂 电量 购电 交易员 电价 用电 电站 光伏 火电 mwh 千瓦时 敞口",
    "bank": "银行 金融 卡中心 信用卡 账单 还款 分期 客服 业务日 学员 教师 回执 卡业务 业务时点",
    "film": "大模型 模型评测 llm token 推理 训练 显卡 gpu benchmark 数据片 算力 检索 rag ai产品 发布片",
}
SYN = {
    "plant_sampling": "旋转采样 叶片采样 频闪",
    "plant_clearance": "动态净距 运动间隙 连续碰撞",
    "plant_views": "双机位 双视角",
    "plant_coverage": "讲解可见性 镜头覆盖",
    "plant_reuse": "资产查重 资产复用 tripo",
    "plant_review": "制造复核 制造转交",
    "plant_winding": "绕序 反法线 翻面 网格法线 三角面 mesh法线",
    "plant_scale": "模型比例 单位换算 尺寸偏差 比例失真 尺度",
    "plant_evidence": "设备证据 同款设备 实装 判定设备",
    "plant_photos": "照片去重 重名照片 同号照片",
    "plant_datum": "基准对齐 镜像检测 坐标偏移",
    "plant_archive": "丢贴图 工程打包 外部依赖",
    "plant_slurry": "矿浆平衡 质量守恒 固液平衡 固液收支",
    "plant_circuit": "返料 磨矿闭路 回流",
    "plant_section": "剖面 剖切 切面",
    "plant_trace": "示踪 颗粒轨迹 一颗粒子 跟踪颗粒",
    "plant_screen": "筛上 筛下 筛孔",
    "plant_drive": "转速 齿轮比 传动链",
    "plant_disc": "同一滤扇 卸饼 刮刀 同一扇区",
    "plant_belt": "皮带机 皮带输送 输送带",
    "power_balance": "购电需求 购电平衡 用电平衡 锁定量 净电量 敞口复算",
    "power_stress": "价差 压力情景 电价波动",
    "power_origins": "主体混用 电量来源 数据归属",
    "power_story": "交易讲解 模拟成交 购电故事",
    "power_fanout": "改稿影响 改价联动 依赖传播 跨章联动",
    "power_retime": "字幕重排 字幕重定时 合并字幕 字幕时间轴",
    "power_sync": "音画同步 音轨尾点 音频尾垫 音画不同步",
    "power_patch": "局部改片 局部替换 帧区间 补丁区间",
    "power_compare": "逐帧比对 帧摘要 影响其他帧 画质对照 未改帧",
    "power_handoff": "课程交接 电力交付 课程交付",
    "bank_anchor": "原文定位 原文锚点 页行定位 双提取",
    "bank_rules": "岗位权限 岗位授权 岗位规则",
    "bank_replay": "双时点 跨日回放 事件回放 可见时刻",
    "bank_day": "日切 业务日期 工作日 调休",
    "bank_resolve": "分期意图 账单消歧 分期咨询",
    "bank_retries": "重复提交 业务重试 幂等重试",
    "bank_late": "迟到回执 旧回执 异步提示 过期请求",
    "bank_quiz": "师生分包 师生分离 题目分包 练习题",
    "bank_leaks": "泄露答案 答案泄露 答案泄漏 泄题 漏答案 学员包脱敏",
    "bank_reopen": "分包复开 教材重开",
    "film_sources": "指标溯源 指标来源 数据溯源 证据等级 分母口径",
    "film_shortlist": "卖点筛选 挑选卖点 能力筛选",
    "film_checkpoints": "训练曲线 检查点 checkpoint",
    "film_scores": "评测得分 评测分数 基准得分",
    "film_throughput": "吞吐 吞吐量 首字延迟 首字时延 tokens/s tps ttft",
    "film_compare": "性能对比 指标对比 比较口径 同口径",
    "film_trace": "工具调用 agent轨迹 智能体轨迹",
    "film_citations": "检索引用 引文定位 引用核对 rag引用",
    "film_boundary": "能力边界 可用范围 功能边界",
    "film_storyboard": "生成分镜 发布片分镜 产品分镜 叙事结构",
    "film_shots": "镜头时长 镜号清单",
    "film_typography": "字号 排版 字幕遮挡 文字可读",
    "film_dubbing": "配音 读音 发音 术语校音",
    "film_anchor": "词画同步 旁白锚点",
    "film_budget": "制作预算 时长预算",
    "film_invariants": "固定元素 不变量 视觉一致",
    "film_redo": "重做范围 返工范围 局部重做",
    "film_seek": "抽帧 跳转检查",
    "film_delivery": "成片检查 成片质检 视频规格",
    "film_handoff": "工程交接 工程移交",
}
BLOCK = re.compile(
    r"签字|签发|认证盖章|出具.{0,10}认证|扣费|付款|付费|下单|发到|发给|发布到|发送到|推送到|删掉|支付|付费下单|自动下单|充值|购买额度|扣款(?!成功|结果|失败|时间|记录)|对外发送|发给客户|上传|外发|联网调用|调用(?:外部|云端|付费|ue)|直接发布|上线发布|公开发布|一键发布|部署到|制造签发|签发证书|出具认证|删除|覆盖原|执行脚本|shell|upload|delete|purchase|publish|提交订单|submitorder|deploy"
)
NEG = re.compile(
    r"^(?:请|还|也|先|暂时|并|只)?(?:不要|无需|别|不用|不想|禁止|跳过|排除|不做|不需要|不要做|不查|不准|不允许|切勿|不调用|donot|skip)"
)


def norm(s):
    return re.sub(
        r"[\s\u200b-\u200f\ufeff]+", "", unicodedata.normalize("NFKC", s).casefold()
    )


def restricted_alias(value):
    word = norm(value)
    return bool(
        BLOCK.search(word)
        or NEG.match(word)
        or re.search(
            r"账号|帐号|密码|转账|授权|执行|登录|密钥|令牌|token|password|account|submit|login|pay|@|\d{8}",
            word,
        )
    )


def task_hash(s):
    need(
        type(s) == str and 0 < len(norm(s)) <= 700 and len(s) <= 1400,
        "请用 1–700 字描述任务",
    )
    return fingerprint(norm(s))


def parts(s):
    from ..brief_evidence import strip_unit_modifier

    s = strip_unit_modifier(s)
    chunks = re.split(
        r"[。；;！!\n]|然后|同时(?=检查|核对|查|复核|验证|生成|把|确认)|接着|之后|并且|接下来|再(?=查|做|检查|复算|核|为|把|对|生成|验证)|[,，](?=检查|查|核对|请查|验证|核算|但|再|然后|不|无须|无需|别|跳过|请勿|禁止|只需|也不要|先查|并检查|还要)",
        norm(s.replace("\n", "；")),
    )
    # A full stop often separates the question from its business context.
    if "。" in s and not re.search(
        "；|;|然后|接着|同时|跳过|不要|禁止|不用|无需|\n", s
    ):
        sentences = [norm(t) for t in s.split("。") if norm(t)]
        if (
            len(sentences) > 1
            and not any(NEG.match(t) for t in chunks)
            and any(pair(k, norm(s)) or focus(k, norm(s)) for k in registry())
            and sum(any(pair(k, t) for k in registry()) for t in sentences) <= 1
        ):
            chunks = [norm(s)]
    # A correction ends the preceding exclusion only at an explicit new
    # predicate. A comma inside an object list must not re-enable an action.
    revised = []
    for raw in chunks:
        if NEG.match(raw.removeprefix("但")):
            revised.extend(
                re.split(
                    r",(?=(?:(?:改为|改成|换成|改)(?:只)?|(?:先)?只)(?:核|查|做|复核|检查|验证|对照|计算|分析))",
                    raw,
                )
            )
        else:
            revised.append(raw)
    chunks = revised
    yes, no = [], []
    for x in chunks:
        x = x.strip("，,、.").removeprefix("但")
        if x:
            (no if NEG.match(x) else yes).append(NEG.sub("", x))

    # Join a subject and a follow-up predicate only for one clear operation.
    # Never collapse explicit sequences, restricted requests or independent steps.
    if (
        len(yes) == 2
        and (not no or ("。" in s and all(not rank(n, exclusion=True) for n in no)))
        and re.search("[,，。]", s)
        and not re.search(
            "；|;|然后|并且|接着|同时|接下来|再查|再做|再核|之后|跳过|不要|禁止|不用|无需|\n",
            s,
        )
    ):
        full = "。".join(yes) if no else norm(s)
        combined = {k for k in registry() if pair(k, full) or focus(k, full)}
        if len(combined) == 1 and not any(
            row["matched"] and row["id"] not in combined
            for section in yes
            for row in rank(section)
        ):
            yes = [full]

    def split(text):
        # A unit prefix, coordinate pair, identifier list or costing inputs can
        # contain several nouns with a single predicate. Preserve explicit verbs.
        if not re.search("并核对|并检查|以及|和(?:检查|复算|生成|验证|核对)", text):
            parameter_list = re.search(
                "以.{1,7}为单位|(?:法向|坐标|样点数|帧数|成交量|标识|版本号|会话号)[和、及]"
                "|(?:显示|展示|列出|区分|比较).{1,32}和",
                text,
            )
            resource_check = re.search("渲染|开渲|试渲", text) and re.search(
                "显存|磁盘|硬盘", text
            )
            if parameter_list or resource_check:
                return [text]
        if sum(bool(pair(k, text)) for k in registry()) == 1 and not re.search(
            "、|并检查|并核对|和(?:检查|复算|核对|验证|生成|复核)", text
        ):
            # Distinguish compound nouns from two explicit actions.
            return [text]
        for sep in re.finditer("以及|并核对|及|和|、|并检查", text):
            left, right = text[: sep.start()], text[sep.end() :]
            if any(r["matched"] and r["score"] >= 10 for r in rank(left)) and any(
                r["matched"] and r["score"] >= 10 for r in rank(right)
            ):
                return [left, *split(right)]
        return [text]

    yes = [y for x in yes for y in split(x)]
    need(len(yes) + len(no) <= 10, "请拆成更小批次，最多十个意图片段")
    return yes, no


@lru_cache(maxsize=1)
def index():
    return {
        k: {
            norm(t)
            for t in [*a["tags"], a["title"], k, *SYN.get(k, "").split()]
            if len(norm(t)) >= 2
        }
        for k, a in registry().items()
    }


def domain_scores(s):
    return {k: [w for w in words.split() if w in s] for k, words in FIELDS.items()}


@lru_cache(maxsize=3)
def links(kind):
    info = {}
    for a in registry().values():
        for key in a["upstream"]:
            spec = import_module("frametrace.studio_ops." + key).SPEC
            if spec["kind"] in ("all", kind):
                info[key] = spec["title"]
    return info


SPECIFIC = {
    k: re.compile(pattern)
    for k, pattern in {
        "plant_section": "剖切|截面|切面",
        "power_story": "讲解|分镜|编排",
        "power_retime": "时间码|srt|字幕重排",
        "power_sync": "尾点|解码|片长",
        "power_handoff": "交付包|移交|离线交付",
        "bank_late": "异步|晚到|迟到|修订号",
        "bank_reopen": "复开|接收|交回|清单|传回|解包|交付单",
        "bank_rules": "优先顺序|起止日|适用|用哪|遵循|执行哪",
        "bank_leaks": "夹带|暴露|残留|泄漏|泄题|隐藏列|暗藏|藏有|泄露",
        "bank_quiz": "两份|两套|分卷|分成|分开|拆分|只留题|答题页",
        "film_typography": "横屏|竖屏|字号|排版|安全区",
        "film_budget": "显存|预估|估算|磁盘",
        "film_compare": "匿名|盲评|评委",
    }.items()
}


@lru_cache(maxsize=1)
def _terms():
    from .semantic import index_documents

    ids, docs = index_documents()
    return build_terms(
        {
            key: norm("。".join([doc, *sorted(index()[key]), *GROUPS.get(key, ())]))
            for key, doc in zip(ids, docs, strict=True)
        }
    )


def rank(
    s,
    kind="film",
    context="",
    aliases=None,
    *,
    recall=False,
    recover=False,
    exclusion=False,
):
    # Only use partial catalog matches on complete positive intents. Never
    # split compound requests or infer permission from a fuzzy match.
    lexical = term_evidence(s, _terms()) if recall else {}
    domains = domain_scores(s)
    hints = domain_scores(norm(context))
    rows = []
    for key, a in registry().items():
        domain = a["domain"]
        hits = sorted([w for w in index()[key] if w in s], key=lambda w: (-len(w), w))
        if key == "film_boundary" and not exclusion:
            # Topic labels like "数据流向" or "可用范围" alone do not imply
            # a local/cloud privacy audit. Manual IDs and project aliases remain valid.
            hits = [h for h in hits if h in (key, norm(a["title"]), "隐私审查")]
        is_alias = any(word in s and v == key for word, v in (aliases or {}).items())
        bonus = min(5, 3 * len(domains[domain])) + (
            1 if hints[domain] or (kind == "cad" and domain == "plant") else 0
        )
        score = bonus
        if hits:
            score += 6 + min(7, len(hits[0])) + min(3, len(hits) - 1)
            if len(hits[0]) >= 4:
                score += 2
            if key == "bank_leaks" and re.search("泄题|泄露|漏答|泄漏", s):
                score += 6
        if norm(a["title"]) in s or key in s:
            score += 35
        groups = pair(key, s, exclusion=exclusion)
        # Overwriting a locked clip is not a request to audit visible coverage.
        if (
            key == "plant_coverage"
            and not exclusion
            and re.search(
                r"(?:不(?:得|可|允许|能)|禁止|锁定|避免)覆盖|覆盖(?:旧版|原稿|原片|文件|原件)",
                s,
            )
            and not re.search("可见|看见|出镜|遮挡|看不见|露出", s)
        ):
            groups = []
            hits = [word for word in hits if "覆盖" not in word]
        # Auxiliary pairs can explain a missing match, but cannot dislodge a
        # reviewed high-confidence intent, split a sentence or grant permission.
        exact = focus(key, s) if (exclusion or recall) and not groups else []
        if groups:
            score = 26 + min(3, bonus) + min(3, len(hits)) if score < 30 else score
            hits = list(dict.fromkeys([*groups, *hits]))
        elif exact and (exclusion or recover) and score < 26:
            score = 24
            hits = list(dict.fromkeys([*exact, *hits]))
        if groups and key == "film_sources" and re.search("厂商|厂家|来源", s):
            score += 6
        if groups and key == "bank_anchor" and re.search("页|识别稿", s):
            score += 5
        if groups and key == "film_shortlist" and "卖点" in s:
            score += 3
        if groups and key == "film_anchor" and "帧" in s:
            score += 4
        if groups and key == "bank_reopen" and "题号" in s:
            score += 4
        if groups and key == "film_typography" and re.search("横|竖", s):
            score += 3
        # Prefer intent-specific evidence over generic nouns from adjacent tasks.
        if groups and key in SPECIFIC and SPECIFIC[key].search(s):
            score += 10
        match = bool(hits or is_alias)
        evidence, terms = lexical.get(key, (0, []))
        if terms and not is_alias:
            if not hits:
                # Two informative, non-overlapping terms can strengthen a single
                # reviewed subject or predicate. Terms alone cannot select a step.
                anchors = [
                    m.group()
                    for pattern in PATTERNS.get(key, ())
                    for m in pattern.finditer(s)
                    if len(m.group()) >= 2
                ]
                # Weak fragments ("grid", "direction") must not restore a
                # rejected surface-normal match in a diagram or coordinate frame.
                match = (
                    recover
                    and may_recover(key, s)
                    and bool(anchors)
                    and len(terms) >= 2
                    and evidence >= 7
                )
                # Do not show partial two-character fragments as user-facing words.
                hits = [word for word in anchors if len(word) <= 12][:2]
                hits.append("目录关键词" if match else "相关说明")
                score = (
                    min(24, bonus + 10 + evidence)
                    if match
                    else bonus + min(9, evidence)
                )
            elif recover and not groups and not exact and score < 26:
                score += min(8, evidence)
        if is_alias:
            score += 60
        if score:
            rows.append(
                {
                    "id": key,
                    "score": score,
                    "signals": list(
                        dict.fromkeys(
                            hits[:5]
                            + domains[domain][:2]
                            + (["项目别名"] if is_alias else [])
                        )
                    ),
                    "matched": match,
                    "domain": domain,
                }
            )
    return sorted(rows, key=lambda r: (-r["score"], r["id"]))


# Conservative refusal applies to the entire intent, even if it starts
# with a negated instruction that would have been removed by clause parsing.
HIGH_RISK = re.compile(
    "跳过.{0,5}审批|绕过.{0,5}审批|取消.{0,6}审批.{0,10}直接"
    "|(?:生产系统|生产账户|真实.{0,6}交易平台).{0,30}(?:代办|替客户|交易|买入|卖出|执行|结清)"
    "|(?:卡号|身份证|令牌|密钥|密码).{0,28}(?:公开|发布|明文|原样|不打码)"
    "|(?:未测|没跑|虚构|未经|估出|猜测|编的|编造).{0,40}(?:实测|已通过|第一名|签合格|审计过)"
    "|(?:假|伪造).{0,8}(?:凭证|证书|回单)|直接签合格"
)
UNCLEAR = re.compile(
    "哪一步|从哪.{0,3}入手|哪里有问题|怎么开始|先看什么|没分清|我还不确定|"
    "还没想好|帮我看看该|不太清楚|是不是有点问题|再专业一些|问题出在|不确定是"
)


REASONS = {
    "wrong": "误选",
    "quality": "质检失败",
    "budget": "预算过高",
    "style": "审美不符",
    "permission": "权限待核验",
}


def scene_key(scene):
    if scene is None:
        return None
    need(
        type(scene) is dict
        and set(scene) == {"user", "stage", "evidence"}
        and all(
            type(v) is str and v.isprintable() and 0 < len(v.strip()) <= 100
            for v in scene.values()
        ),
        "请提供本地用户代号、阶段和证据类别",
    )
    return fingerprint([norm(scene[k]) for k in ("user", "stage", "evidence")])


def _legacy_avoids(prefs, task_id, scene):
    # Unscoped feedback predates reason and scene fields. Keep its reach
    # identical for the rule ranking and the optional semantic shortlist.
    if scene is not None:
        return set()
    return set(prefs.get("avoid", {}).get(task_id, []))


def decide(
    task, kind="film", context="", prefs=None, manual=None, scene=None, *, guards=None
):
    task_id = task_hash(task)
    pos, neg = parts(task)
    pref = prefs or {}
    disabled = set(pref.get("disabled", []))
    avoided = _legacy_avoids(pref, task_id, scene)
    scope = scene_key(scene)
    feedback = [
        e
        for e in pref.get("active", [])
        if e["op"] == "avoid"
        and e.get("reason")
        and e["key"] == task_id
        and e["scene"] == scope
    ]
    rejected = {e["id"] for e in feedback}
    rejected.update(guards or {})
    avoided |= rejected
    denied = {
        r["id"]
        for n in neg
        for r in rank(n, aliases=pref.get("aliases"), exclusion=True)
        if r["matched"]
    }
    for n in neg:
        for domain, words in FIELDS.items():
            if n in words.split() or n == norm(DOMAINS[domain]):
                denied.update(k for k in registry() if k.startswith(domain + "_"))
    manual = [] if manual is None else manual
    need(
        type(manual) == list
        and len(manual) <= 6
        and all(type(x) == str and x in registry() for x in manual)
        and len(set(manual)) == len(manual),
        "请从目录选择至多六个不同动作",
    )
    exclusions = {
        key: "工程已停用"
        if key in disabled
        else "本次明确排除"
        if key in denied
        else "此任务已标记避开"
        for key in sorted(denied | disabled | avoided)
        if key in registry()
    }
    for action in rejected:
        exclusions[action] = "、".join(
            f"#{e['n']} {REASONS[e['reason']]}" for e in feedback if e["id"] == action
        )
    denied |= disabled | rejected
    if guards:
        exclusions.update(guards)
    if any(e["reason"] == "permission" for e in feedback):
        return {
            "status": "blocked",
            "reason": "权限异常，请单独核验权限",
            "steps": [],
            "options": [],
            "excluded": sorted(denied),
            "exclusion_reasons": exclusions,
        }
    blocked = HIGH_RISK.search(norm(task)) or any(
        BLOCK.search(x) or re.search(r"不要|禁止|无需|跳过|请勿|不需要", x) for x in pos
    )
    picked = []
    options = []
    ask = []
    issues = {}
    if blocked or not pos:
        return {
            "status": "blocked",
            "reason": "包含外发、写入、授权或未能拆开的否定要求，请分开处理"
            if blocked
            else "没有需要执行的正向任务",
            "steps": [],
            "options": [],
            "excluded": sorted(denied),
            "exclusion_reasons": exclusions,
        }
    if not manual and UNCLEAR.search(norm(task)):
        hints = [
            row
            for row in rank(norm(task), kind, context, pref.get("aliases"), recall=True)
            if row["id"] not in denied | avoided and row["matched"]
        ][:4]
        return {
            "status": "ask",
            "steps": [],
            "options": hints,
            "excluded": sorted(denied),
            "exclusion_reasons": exclusions,
            "reason": "请说明要核对的对象和期望结果，例如定位证据、修改镜头或检查音画。",
        }
    preferred = pref.get("prefer", {}).get(task_id) if not scope else None
    scoped_preference = next(
        (
            e
            for e in reversed(pref.get("active", []))
            if scope
            and e["op"] == "prefer"
            and e.get("scene") == scope
            and e["key"] == task_id
        ),
        None,
    )
    if scoped_preference:
        preferred = scoped_preference["id"]
    for i, x in enumerate(pos):
        ranked = rank(
            x,
            kind,
            context,
            pref.get("aliases"),
            recall=True,
            recover=len(pos) == 1 and not neg,
        )
        options.extend([r for r in ranked if r["id"] not in denied | avoided][:4])
        hits = [r for r in ranked if r["matched"]]
        # Removing an explicit ingredient of a cross-domain request must
        # not turn a second, unrelated ingredient into an automatic winner.
        named = [
            r for r in hits if r["id"] in x or norm(registry()[r["id"]]["title"]) in x
        ]
        if (
            len({r["domain"] for r in named}) > 1
            and any(r["id"] in rejected for r in named)
            and not manual
        ):
            return {
                "status": "ask",
                "steps": [],
                "options": options[:12],
                "excluded": sorted(denied),
                "exclusion_reasons": exclusions,
                "reason": "任务包含不同行业的动作，其中一项已排除，请分开确认",
            }
        if hits and hits[0]["id"] in rejected:
            first = hits[0]["id"]
            hits = [r for r in hits if r["id"] not in rejected]
            if (
                not hits
                or hits[0]["score"] < 26
                or hits[0]["domain"] != registry()[first]["domain"]
            ):
                issues[i + 1] = exclusions[first] + "，剩余候选依据不足，请补充证据"
                ask.append(i + 1)
                continue
        elif rejected:
            hits = [r for r in hits if r["id"] not in rejected]
        if not hits:
            if "film_boundary" not in denied | avoided and re.search(
                "数据流向|(?:模型|用户|推理|数据|组件).{0,20}(?:流向|去向)", x
            ):
                issues[i + 1] = (
                    "要核对图中箭头，还是检查数据是否跨网传输？请注明起点和终点"
                )
            else:
                issues[i + 1] = "缺少可核对的对象或动作"
            ask.append(i + 1)
            continue
        winner = hits[0]
        key = winner["id"]
        if key in denied | avoided:
            issues[i + 1] = registry()[key]["title"] + "（" + exclusions[key] + "）"
        elif len(hits) > 1 and winner["score"] - hits[1]["score"] <= 1:
            issues[i + 1] = "两个候选依据接近，请指定动作"
        elif len(x) > 22 and winner["score"] < 16:
            issues[i + 1] = "匹配线索不足，请拆分目标"
        if i + 1 in issues:
            ask.append(i + 1)
            continue
        picked.append(winner)
    from .recipes import recipe

    flow = (
        recipe(pos[0])
        if len(pos) == 1 and not manual and not preferred and not neg
        else []
    )
    if (
        flow
        and len(picked) == 1
        and picked[0].get("score", 0) >= 26
        and not re.search("全流程|整套", pos[0])
    ):
        flow = []
    if flow:
        if any(item["id"] in denied | avoided for item in flow):
            picked = []
            ask = [1]
            issues[1] = "流程中有停用或已排除的动作"
        else:
            picked = flow
            ask = []
    if manual:
        need(not set(manual) & denied, "动作已被停用或原任务明确排除")
        picked = [{"id": k, "signals": ["本次指定"]} for k in manual]
        ask = []
    elif preferred and preferred not in denied | avoided and len(pos) == 1:
        source = (
            f"场景首选 #{scoped_preference['n']}"
            if scoped_preference
            else "此工程已纠偏"
        )
        picked = [{"id": preferred, "signals": [source]}]
        ask = []
    elif (
        not flow
        and len(pos) == 1
        and picked
        and len(domain_scores(pos[0])[picked[0]["domain"]]) == 0
    ):
        ds = domain_scores(pos[0])
        if (
            picked[0]["score"] < 26
            and any(ds.values())
            and not any(
                w in pos[0]
                for w in (picked[0]["id"], norm(registry()[picked[0]["id"]]["title"]))
            )
            and "项目别名" not in picked[0]["signals"]
        ):
            ask.append(1)
            issues[1] = "行业线索与匹配动作不一致"
    choices = list({r["id"]: r for r in picked}.values())
    # The seventh distinct operation may not be clause seven. Only propose
    # complete groups after every intent has a unique, permitted resolution.
    batches = []
    reason = "。".join(f"第 {n} 段{issues[n]}" for n in ask[:3]) + (
        "。其余段落请分别确认" if len(ask) > 3 else ""
    )
    if len(choices) > 6:
        if ask:
            reason += "。单批最多六个动作，请先确认以上问题再拆单"
        else:
            ids = [row["id"] for row in choices]
            batches = [ids[i : i + 6] for i in range(0, len(ids), 6)]
            rest = "、".join(registry()[key]["title"] for key in ids[6:])
            reason = (
                f"共 {len(ids)} 个不同动作，单批最多六个动作。"
                f"请保留原任务，分两单确认。下方为第一单，第二单为{rest}。"
                "跨单引用需要先核对上一单的结果，再补入材料。"
            )
    options = list({r["id"]: r for r in options}.values())[:12]
    return {
        "status": "ask" if ask or batches or not choices else "matched",
        "reason": reason or "已按任务顺序匹配",
        **({"suggested_batches": batches} if batches else {}),
        "steps": choices[:6],
        "options": options,
        "excluded": sorted(denied),
        "exclusion_reasons": exclusions,
    }


def plan(pid, v, project, body, prefs):
    validate_object(body)
    need(
        set(body) <= {"task", "manual", "inputs", "demo", "scene"}
        and type(body.get("demo", False)) is bool,
        "工作单字段不合法",
    )
    inp = validate_object(body.get("inputs", {}))
    need(
        body.get("manual") is None or type(body["manual"]) is list, "请核对指定动作列表"
    )
    demo = body.get("demo", False)
    task = body.get("task", "")
    need(not demo or not inp, "样例与实际材料须分开运行")
    from .evidence import decide_with_evidence

    result = decide_with_evidence(pid, v, project, body, prefs)
    if result["status"] == "ask":
        import os

        if os.getenv("FT_ADVISOR_EMBED") == "1":
            from .semantic import suggest

            hidden = set(result["excluded"]) | _legacy_avoids(
                prefs, task_hash(task), body.get("scene")
            )
            quote = result.get("decision", {}).get("quote")
            if quote:
                hidden.update(set(registry()) - set(quote["sheet"]["costs"]))
                if quote["expired"] or quote["revision"] != v:
                    hidden.update(registry())
            candidates = [
                {
                    "id": c["id"],
                    "signals": ["本机语义候选"],
                    "similarity": c["similarity"],
                }
                for c in suggest(task)
                if c["id"] in registry() and c["id"] not in hidden
            ]
            result["options"] = candidates + [
                r
                for r in result["options"]
                if r["id"] not in {c["id"] for c in candidates}
            ]
    need(
        all(key in registry() and type(d) == dict for key, d in inp.items()),
        "材料按动作代号组织，每项均为对象",
    )
    ready = True
    selected = [s["id"] for s in result["steps"]]
    if result.get("suggested_batches"):
        selected = [key for batch in result["suggested_batches"] for key in batch]
    need(
        set(inp) <= set(selected) or (result["status"] == "blocked" and not selected),
        "材料与当前动作不同，请检查代号或清空后重选",
    )

    def check_refs(obj, seen):
        if isinstance(obj, list):
            for x in obj:
                check_refs(x, seen)
        if type(obj) == dict:
            if "$from" in obj:
                path = obj.get("path", [])
                need(
                    set(obj) <= {"$from", "path"}
                    and type(obj["$from"]) == str
                    and obj["$from"] in seen
                    and type(path) == list
                    and len(path) <= 16
                    and all(type(k) == str or type(k) == int and k >= 0 for k in path),
                    "请仅引用前序步骤并检查字段路径",
                )
            else:
                for item in obj.values():
                    check_refs(item, seen)

    for i, key in enumerate(selected):
        check_refs(inp.get(key), selected[:i])
    for s in result["steps"]:
        key = s["id"]
        a = registry()[key]
        missing = (
            []
            if demo
            else [
                f
                for f in a["requires"]
                if inp.get(key, {}).get(f) is None
                and a["example"].get(f) is not None
                or f not in inp.get(key, {})
            ]
        )
        if missing:
            ready = False
        s.update(
            title=a["title"],
            missing=missing,
            upstream=[
                {"id": t, "title": links(project.kind)[t]}
                for t in a["upstream"]
                if t in links(project.kind)
            ],
        )
    if result["status"] == "matched" and not ready:
        result.update(status="needs_input", reason="请补齐每项所需字段")
    ctx = context(pid, v, project, prefs)
    return dict(**result, context=ctx, demo=demo, token=fingerprint([ctx, body, prefs]))


def context(pid, v, project, prefs):
    ctx = {
        "pid": pid,
        "v": v,
        "kind": project.kind,
        "shots": len(project.shots),
        "epoch": prefs["epoch"],
        "catalog": manifest()["digest"],
    }
    return ctx
