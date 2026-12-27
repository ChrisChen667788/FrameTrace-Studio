"""Drawing intake and shared primitives for edition 2."""

import math, json, re, hashlib


def field(key, name, typ, default, **kw):
    return dict(key=key, label=name, type=typ, default=default, **kw)


def number(key, name, default, low=0.1, high=5000, **kw):
    return field(key, name, "number", default, min=low, max=high, **kw)


def form(title, hint, *fields):
    return dict(title=title, hint=hint, kind="cad", fields=list(fields))


def need(ok, text="输入内容不完整，请核对字段"):
    if not ok:
        raise ValueError(text)


def nums(num, low=0.1, high=5000):
    need(
        type(num) in (int, float) and low <= num <= high and math.isfinite(num),
        f"请填写 {low} 至 {high} 的有限数值",
    )
    return num


def label(value):
    need(
        isinstance(value, str)
        and re.fullmatch(r"[\w .·()-]{1,50}", value)
        and value.strip(),
        "代号或名称需为 1 至 50 个字符，不能包含路径或特殊符号",
    )
    return value.strip()


def dump(ctx, name, data):
    raw = json.dumps(
        data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
    ).encode()
    (ctx.out / name).write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


SPEC = form(
    "工程图纸接收单",
    "把原图登记与建模、制造批准分开。缺项保留为草稿。",
    field("sheet", "图号", "text", "FT-101"),
    field("rev", "图纸修订", "text", "A"),
    field("unit", "图面单位", "select", "mm", options=["mm", "in", "未知"]),
    number("count", "应收页数", 2, 1, 120, step=1),
    field(
        "pages",
        "实收页码及版次",
        "json",
        [{"page": 1, "rev": "A"}, {"page": 2, "rev": "A"}],
    ),
    field("scope", "使用范围", "text", "装配原理示意"),
    field("checker", "参数复核人", "text", ""),
)


def run(ctx, d):
    count = d["count"]
    nums(count, 1, 120)
    need(type(count) == int and isinstance(d["pages"], list) and len(d["pages"]) <= 240)
    issues = []
    pages = {}
    for item in d["pages"]:
        need(
            type(item) == dict
            and type(item.get("page")) == int
            and 1 <= item["page"] <= count
            and type(item.get("rev")) == str,
            "页号、版次格式有误",
        )
        i = item["page"]
        if i in pages:
            issues.append(f"第 {i} 页重复")
        if d["rev"] != item["rev"]:
            issues.append(f"第 {i} 页修订不符")
        pages[i] = item["rev"]
    for i in range(1, count + 1):
        if i not in pages:
            issues.append(f"缺少第 {i} 页")
    for k in ("sheet", "rev", "scope", "checker"):
        if not isinstance(d.get(k), str) or not d[k].strip():
            issues.append(
                next(f["label"] for f in SPEC["fields"] if f["key"] == k) + "待补"
            )
    if d["unit"] != "mm":
        issues.append("请确认或转换为 mm 后再建模")
    info = dict(
        intake=d,
        nominal=ctx.project.params,
        eligible=not issues,
        issues=issues,
        manufacturing_approved=False,
    )
    digest = dump(ctx, "intake.json", info)
    return dict(
        summary="收件暂挂" if issues else "已具备建模候选资料",
        rows=[
            {"页码": i, "实收": pages.get(i, "缺失"), "应收": d["rev"]}
            for i in range(1, count + 1)
        ],
        data=dict(eligible=not issues, sha256=digest),
        warnings=issues,
    )
