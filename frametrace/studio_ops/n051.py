from ..cinema_text import reading
from .n050 import *

SPEC = spec(
    "逐帧冲突与遮挡",
    "叠加层逐项与安全线和保留区域求交。区域从左上角取像素，按镜内帧指定时段。",
    grid(
        "zones",
        "保护区域，end 为不含的末帧",
        [dict(name="字幕", rect=[64, 564, 1216, 688], start=0, end=1440)],
    ),
    num("rate", "每秒朗读单位上限（汉字、数字逐字，连续拉丁字母算一个单位）", 6, 1, 30),
    area("caption", "字幕排版样稿（按实际换行，留空检查镜头字幕）"),
    grid("terms", "禁止断行的专用词", []),
    kind="film",
)


def problems(o, zones):
    need(type(zones) == list and len(zones) <= 80, "保护区过多")
    for z in zones:
        x, y, r, b = z["rect"]
        need(
            0 <= x < r <= 1280
            and 0 <= y < b <= 720
            and 0 <= z["start"] < z["end"] <= 1440,
            "保护区时空范围无效",
        )
        whole(z["start"], 0, 1439)
        whole(z["end"], 1, 1440)
        expect(z["name"], 40)
    issues = []
    for box in o["boxes"]:
        x, y, r, b = box["rect"]
        if x < 64 or y < 36 or r > 1216 or b > 684:
            issues.append((box["start"], box["text"], "超出安全边"))
        for z in zones:
            u, v, w, h = z["rect"]
            a = max(z["start"], box["start"])
            if (
                a < min(z["end"], o["frames"])
                and max(x, u) < min(r, w)
                and max(y, v) < min(h, b)
            ):
                issues.append((a, box["text"], z["name"]))
    return [
        {"首个问题帧": o["offset"] + a, "条目": s, "碰撞": n}
        for a, s, n in sorted(issues)
    ]


def active(ctx):
    o = latest(ctx, "n050")["overlay"]
    need(
        o["theme"] == theme(ctx)[1] and o["edit"] == fingerprint(edit(ctx)),
        "母版或剪辑有更新，请重新生成动效",
    )
    return o


def run(ctx, d):
    o = active(ctx)
    errors = problems(o, d["zones"])
    need(len(d.get("caption", "")) <= 5000, "字幕样稿最多 5000 字")
    need("narration" in o and "caption" in o, "请重新运行动效生成以更新口播信息")
    read = reading(
        o["narration"],
        d.get("caption") or o["caption"],
        o["frames"],
        d.get("rate", 6),
        d.get("terms", []),
    )
    style = o["style"]
    ratios = {k: round(check(style["bg"], style[k]), 3) for k in ("fg", "accent")}
    if read["fast"]:
        errors.append(
            {
                "首个问题帧": o["offset"],
                "条目": "旁白",
                "碰撞": f"每秒 {read['units_per_second']} 个朗读单位超过阈值 {read['limit']}",
            }
        )
    for wrap in read["wraps"]:
        errors.append(
            {
                "首个问题帧": o["offset"],
                "条目": wrap["boundary"],
                "碰撞": f"第 {wrap['line']} 行 · {wrap['reason']}",
            }
        )
    dump(ctx, "issues.json", errors)
    dump(ctx, "readability.json", dict(reading=read, contrast=ratios))
    return result(
        f"{len(errors)} 项问题 · 估算每秒 {read['units_per_second']} 个朗读单位",
        errors[:80],
        ready=not errors,
        key=fingerprint(o),
        reading=read,
        contrast=ratios,
    )
