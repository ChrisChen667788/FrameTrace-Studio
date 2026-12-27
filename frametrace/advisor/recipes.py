"""End-to-end reviews. Only for explicit workflow intent, never a narrow edit."""

RECIPES = [
    (
        "选矿工艺讲解",
        "plant",
        "萤石 选矿 矿山 矿浆 磨矿",
        "plant_evidence plant_circuit plant_slurry plant_trace plant_coverage",
    ),
    (
        "圆盘过滤动画",
        "plant",
        "过滤机 滤扇 圆盘过滤",
        "plant_evidence plant_disc plant_sampling plant_views plant_coverage",
    ),
    (
        "工业资产交接",
        "plant",
        "三维资产 工业图纸 机械模型 设备建模 零件",
        "plant_evidence plant_scale plant_datum plant_clearance plant_archive plant_review",
    ),
    (
        "购电培训课程",
        "power",
        "电力 电网 购电 发电厂",
        "power_origins power_balance power_stress power_story power_retime power_handoff",
    ),
    (
        "电力课程改版",
        "power",
        "电力 电网 购电 电厂",
        "power_fanout power_patch power_compare power_retime power_sync power_handoff",
    ),
    (
        "卡中心培训",
        "bank",
        "卡中心 信用卡 银行",
        "bank_anchor bank_rules bank_replay bank_quiz bank_leaks bank_reopen",
    ),
    (
        "分期客服演练",
        "bank",
        "账单分期 分期客服 分期业务",
        "bank_rules bank_day bank_resolve bank_retries bank_late",
    ),
    (
        "模型产品发布片",
        "film",
        "大模型 llm 模型产品 ai产品",
        "film_sources film_shortlist film_storyboard film_shots film_dubbing film_delivery",
    ),
    (
        "模型实测对比片",
        "film",
        "大模型 llm 推理 评测",
        "film_sources film_scores film_throughput film_compare film_typography film_delivery",
    ),
    (
        "数据片终审",
        "film",
        "大模型 数据片 发布片",
        "film_anchor film_invariants film_redo film_seek film_delivery film_handoff",
    ),
]


def recipe(s):
    import re

    if not re.search(
        "整套|全流程|做个|做一|制作|策划|出一|做.*(?:视频|动画|课程|培训|演练|发布片|讲解)|课程改版|终审|交接流程",
        s,
    ):
        return []
    hits = []
    for i, (label, domain, patterns, steps) in enumerate(RECIPES):
        if not any(term in s for term in patterns.split()):
            continue
        if i == 4 and not re.search("改版|重制|重做|局改|改稿", s):
            continue
        if i == 8 and not re.search("性能对比|实测对比|评测片|对比片", s):
            continue
        if i == 9 and "终审" not in s:
            continue
        hits.append((label, domain, steps))
    if not hits or len({h[1] for h in hits}) > 1:
        return []
    label, domain, steps = hits[-1]
    return [
        {"id": key, "domain": domain, "signals": [label, "整套流程"]}
        for key in steps.split()
    ]
