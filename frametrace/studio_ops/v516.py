from ..production import *

SPEC = spec(
    "同题盲评",
    "每题一对盲号，填写真实材料摘要、统一预算、耗时和 0–100 分。失败项保留在分母。",
    grid("pairs", "配对记录", []),
    text("panel", "本轮评审编号", ""),
)


def compare(pairs):
    seen = set()
    points = {"A": 0, "B": 0, "tie": 0, "failedA": 0, "failedB": 0}
    rows = []
    for r in seq(pairs, 500):
        code = expect(r["case"])
        need(code not in seen, "题号重复")
        seen.add(code)
        a, b = r.get("A", {}), r.get("B", {})
        need(
            a
            and b
            and a["source"] == b["source"]
            and re.fullmatch("[0-9a-f]{64}", a["source"]),
            "必须两边都有记录且输入摘要一致",
        )
        need(real(a["budget"], 0) == real(b["budget"], 0), "预算条件不同")

        def score(k, x):
            need(x["status"] in ("failed", "ok"), "状态须为 ok 或 failed")
            real(x["seconds"], 0)
            if x["status"] == "failed":
                points["failed" + k] += 1
                return -1
            return real(x["score"], 0, 100)

        x, y = score("A", a), score("B", b)
        winner = "tie" if x == y else "A" if x > y else "B"
        points[winner] += 1
        rows.append(
            {
                "题号": code,
                "A 状态": a["status"],
                "B 状态": b["status"],
                "A 秒": a["seconds"],
                "B 秒": b["seconds"],
                "优胜": winner,
            }
        )
    return rows, points


def run(ctx, d):
    panel = expect(d["panel"])
    rows, pts = compare(d["pairs"])
    dump(
        ctx,
        "paired.json",
        dict(reviewer=panel, rows=rows, counts=pts, sha=fingerprint(d["pairs"])),
    )
    return result(
        f"有效对照 {len(rows)} 组 · A {pts['A']} 胜 · B {pts['B']} 胜 · 平 {pts['tie']}",
        rows,
        ["本机录入记录，不自动证明材料真实性或显著性。"],
        **pts,
    )
