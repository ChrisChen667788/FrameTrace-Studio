"""Hand-authored teaching recipes. No customer data, remote requests or script execution."""

from .flow import FORMAT, operation


def ref(path):
    return {"$from": "source.data." + path}


def node(key, step, **kwargs):
    return {"id": key, "step": step, "inputs": kwargs}


def example(key):
    title, step, _, _, _ = RECIPES[key]
    inputs = operation(step)[0].example
    return {"title": title, "id": key, "step": step, "inputs": inputs}


RECIPES = {
    "mine": (
        "选矿 · 返料与精矿",
        271,
        "t/h",
        [("精矿", "product_t_h"), ("返料", "recycle_t_h")],
        "稳态下精矿干量为 {K1}，返料干量为 {K2}。",
    ),
    "power": (
        "电力 · 同时负荷",
        288,
        "kW",
        [("同时峰值", "peak_kw"), ("分项峰值之和", "sum_of_peaks_kw")],
        "同时峰值为 {K1}，各支路峰值之和为 {K2}。",
    ),
    "service": (
        "业务 · 两工位等待",
        362,
        "分钟",
        [("工位一", "stations.0.mean_wait"), ("工位二", "stations.1.mean_wait")],
        "两个工位的平均等待分别为 {K1}、{K2}。",
    ),
    "model": (
        "大模型 · 配对评测",
        351,
        "道",
        [
            ("由错到对", "counts.gain"),
            ("由对到错", "counts.loss"),
            ("两次均对", "counts.both_hit"),
            ("两次均错", "counts.both_miss"),
            ("资料不足", "counts.incomplete"),
        ],
        "由错到对 {K1}，由对到错 {K2}，资料不足 {K5}。",
    ),
    "part": (
        "机械 · 托座尺寸",
        251,
        "mm",
        [("宽", "size_mm.0"), ("高", "size_mm.1"), ("长", "size_mm.2")],
        "托座宽 {K1}，高 {K2}，长 {K3}。",
    ),
}


def make(key, inputs):
    if type(key) is not str or key not in RECIPES:
        raise ValueError("请选择已有讲解流程")
    title, step, unit, spec, sentence = RECIPES[key]
    if type(inputs) is not dict or set(inputs) != set(operation(step)[0].fields):
        raise ValueError("请按流程填写全部源参数")
    all_zero = False
    if key in ("service", "power"):
        task, runner = operation(step)
        data = runner(task, inputs)[0]["data"]
        if key == "service":
            places = data["stations"]
            if len(places) != 2 or any(len(row["station"]) > 8 for row in places):
                raise ValueError("此讲解模板需要两个工位，每个工位代号至多 8 个字符")
            spec = [
                (ref("stations.0.station"), "stations.0.mean_wait"),
                (ref("stations.1.station"), "stations.1.mean_wait"),
            ]
            sentence = {
                "$join": [
                    ref("stations.0.station"),
                    " 平均等待 {K1}，",
                    ref("stations.1.station"),
                    " 平均等待 {K2}。",
                ]
            }
            all_zero = not any(row["mean_wait"] for row in places)
        else:
            all_zero = data["sum_of_peaks_kw"] == 0
    metrics = [
        {
            "id": f"K{i}",
            "source": f"N{step}",
            "value": ref(path),
            "decimals": 0 if key == "model" else 2,
            "unit": unit,
        }
        for i, (_, path) in enumerate(spec, 1)
    ]
    if key == "part":
        drawing = node("size", 325, size=[ref(spec[0][1]), ref(spec[1][1])], ms=3600)
    elif all_zero:
        drawing = node(
            "graph",
            177,
            title=title + " · 零值对照",
            unit=unit,
            ceiling=1,
            rows=[
                {"name": name, "actual": ref(path), "target": 0} for name, path in spec
            ],
        )
    else:
        drawing = node(
            "graph",
            171,
            title=title,
            unit=unit,
            rows=[{"name": name, "value": ref(path)} for name, path in spec],
        )
    return {
        "format": FORMAT,
        "nodes": [
            {"id": "source", "step": step, "inputs": inputs},
            drawing,
            node("copy", 210, script=sentence, metrics=metrics),
            node(
                "subtitle",
                181,
                cues=[{"start": 0, "end": 5400, "text": {"$from": "copy.data.text"}}],
            ),
        ],
    }
