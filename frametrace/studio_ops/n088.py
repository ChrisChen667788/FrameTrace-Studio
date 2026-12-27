import wave, array, sys, hashlib
from .v512 import decode
from .v500 import positive, code
from ..production import (
    spec,
    upload,
    grid,
    text,
    toggle,
    seq,
    need,
    result,
    dump,
    fingerprint,
    expect,
)

SPEC = spec(
    "配音同句复听",
    "同一句上传两个已获许可的试听音频。按术语错读、削波、可懂度和费用筛选。导出便于盲听的匿名声轨。",
    text("line", "同题文本", "这一段只核对装配标记。"),
    upload("a", "音频 A", ".wav,.m4a,.ogg,.webm"),
    upload("b", "音频 B", ".wav,.m4a,.ogg,.webm"),
    toggle("consent", "已获内部试听及导出授权"),
    grid(
        "votes",
        "按 A、B 顺序填写，评分为 1–5，未复听时保持零",
        [
            dict(provider=x, version="待填", ticket="", errors=0, clarity=0, cents=0)
            for x in ["MiniMax", "MOSS"]
        ],
    ),
)


def run(ctx, d):
    need(d["consent"] is True and len(seq(d["votes"], 2)) == 2, "需要两份获准样本")
    rows = []
    rank = []
    ids = []
    for key, v in zip("ab", d["votes"]):
        name = code(v["provider"])
        version = code(v["version"])
        ticket = code(v["ticket"])
        errors = positive(v["errors"], lo=0)
        score = positive(v["clarity"], 5, 0)
        cost = positive(v["cents"], lo=0)
        pcm, peak = decode(d[key], ctx.out)
        samples = array.array("h", pcm)
        if sys.byteorder == "big":
            samples.byteswap()
        clip = sum(x in (-32768, 32767) for x in samples)
        sha = hashlib.sha256(pcm).hexdigest()
        need(sha not in ids, "两个样本解码后相同")
        ids.append(sha)
        with wave.open(str(ctx.out / (key + ".wav")), "wb") as f:
            f.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            f.writeframes(pcm)
        if not errors and not clip and score >= 4:
            rank.append((-score, cost, key))
        rows.append(
            dict(
                样本=key,
                来源=name,
                版本=version,
                复听单=ticket,
                削波样点=clip,
                错读=errors,
                评分=score,
                峰值=peak,
                秒数=round(len(pcm) / 96000, 3),
            )
        )
    pick = min(rank)[2] if rank else None
    dump(
        ctx,
        "listening.json",
        dict(
            rows=rows,
            pick=pick,
            pcm=ids,
            text=fingerprint(expect(d["line"], 2000)),
            votes=d["votes"],
        ),
    )
    return result(
        "推荐样本 " + pick if pick else "待复听或重录",
        rows,
        ["术语和可懂度使用人工复听记录，未验证即梦账户权限。"],
        pick=pick,
    )
