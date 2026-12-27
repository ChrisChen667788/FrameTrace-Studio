"""Join cut ranges to reviewed quotations. No export of discarded raw data."""

from ..production import *
from .n017 import previous, slug
from .n024 import run as reviewed

SPEC = spec(
    "原文与分镜核对",
    "先完成原文锚点、跨课关联与逐条裁决。时间为整数帧，出点不含。裁剪同一份讲稿、字幕与题目。",
    text("course", "课程", "教学"),
    option("audience", "受众", "内部", "公开"),
    text("source", "资料代号", "B03"),
    text("customer", "客户代号", "DEMO"),
    num("fps", "帧率", 24, 1, 120, step=1),
    grid(
        "segments",
        "镜号、结论、页码、帧区间与识别依据",
        [
            dict(
                shot=s,
                claim=c,
                page=1,
                customer="DEMO",
                start=i * 96,
                end=i * 96 + 96,
                method="text",
                confidence=None,
                unit="°C",
            )
            for i, (s, c) in enumerate([("S01", "C01"), ("S03", "C02")])
        ],
    ),
)


def tc(frame, fps):
    t = round(frame * 1000 / fps)
    return f"{t // 3600000:02}:{t // 60000 % 60:02}:{t // 1000 % 60:02},{t % 1000:03}"


def run(ctx, d):
    src = previous(ctx, "n021")
    need(
        src["source"] == slug(d["source"])
        and src.get("customer", "DEMO") == slug(d["customer"]),
        "原件或客户不匹配",
    )
    cuts = reviewed(ctx, d)["rows"]
    wanted = {(row["镜号"], row["结论"]): row for row in cuts}
    proof = previous(ctx, "n023")
    seen = set()
    rows = []
    lines = []
    end = 0
    for part in seq(d["segments"]):
        key = part["shot"], part["claim"]
        if key not in wanted:
            continue
        need(
            key not in seen and part["customer"] == d["customer"], "同镜重复或客户错配"
        )
        seen.add(key)
        rec = wanted[key]
        a, b = part["start"], part["end"]
        need(
            type(a) == type(b) == int and end <= a < b <= d["fps"] * 36000,
            "重叠、逆序或超长片段",
        )
        end = b
        hit = src["targets"][key[1]]["hits"][0]
        need(hit["page"] == part["page"], "页码不符")
        q = rec["摘录"]
        u = part.get("unit", "")
        need(
            not u or re.search(r"(?<![a-zA-Z])" + re.escape(u) + r"(?![A-Za-z/])", q),
            "计量单位与原文不符",
        )
        conf = part.get("confidence")
        need(
            (part["method"] == "ocr" and 0.98 <= real(conf) <= 1)
            or (part["method"] == "text" and conf is None),
            "OCR 置信度不足或来源不明，转人工复核",
        )
        body = f"【{rec['类型']} · {key[1]}】{q}"
        lines.append(
            f"{len(lines) + 1}\n{tc(a, d['fps'])} --> {tc(b, d['fps'])}\n{body}\n"
        )
        rows.append(
            {
                **rec,
                "入帧": a,
                "出帧": b,
                "朗读": body,
                "题目": f"第 {hit['page']} 页对 {key[1]} 有何说明？",
                "定位": hit,
                "识别置信度": conf,
            }
        )
    need(seen == wanted.keys(), "存在未绑定镜头")
    (ctx.out / "review.srt").write_text("\n".join(lines))
    dump(ctx, "lesson.json", dict(fps=d["fps"], source=src["sha256"], items=rows))
    return result(
        f"{len(rows)} 镜 · {d['audience']}核稿",
        rows,
        until=proof["until"],
        source_hashes=[src["sha256"]],
    )
