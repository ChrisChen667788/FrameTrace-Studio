"""Timeline preflight explicit about operator-provided time and cost assumptions."""

from .x401 import *

SPEC = spec(
    "合成预估与影响范围",
    "根据上次中间片的文件摘要及本次画面依赖，逐镜估算需重建范围。使用本机自填吞吐和单价，不连接云端或产生订单。",
    option("size", "画幅", "640", "1280", "1920"),
    num("rate", "每秒可处理帧数（估计）", 48, 0.01, 10000),
    num("price", "机时单价（元/小时）", 0, 0, 10000),
    num("minutes", "人工复核（分钟）", 0, 0, 10000),
    text("timeline", "时间线指纹，留空读取最新", ""),
    kind="film",
)


def run(ctx, d):
    doc, sig = plan(ctx, d.get("timeline", ""))
    src = None if doc["independent"] else source(ctx)
    regions = {s["id"]: s for s in report(ctx)["shots"]} if src else {}
    jobs, _ = render_segments(
        ctx, doc, int(d["size"]), src, regions, False, estimate=True
    )
    affected = sum(j["frames"] for j in jobs if j["state"] == "重建")
    cost = (affected + doc["programFrames"]) / real(d["rate"], 0.01, 10000)
    money = cost * real(d["price"], 0, 10000) / 3600
    rows = []
    for c, j in zip(doc["cuts"], jobs):
        start = c["program"]
        end = start + c["frames"]
        rows.append(
            {
                "镜号": j["id"],
                "画面": j["state"],
                "合成帧": f"[{start}, {end})",
                "出场重叠": f"[{end - c['handles'][1]}, {end})"
                if c["handles"][1]
                else "无",
                "锁": "全部" if c["locked"] else "、".join(c.get("locks", [])) or "无",
            }
        )
    return result(
        f"重建 {affected} 帧 · 全片合成 {doc['programFrames']} 帧 · 预计 {cost:.1f} 秒 · ¥{money:.2f}",
        rows,
        ["未实测吞吐或账单，人工估时单列。"],
        seconds=cost,
        fee=money,
        manual_minutes=d["minutes"],
        jobs=jobs,
        timeline=sig,
    )
