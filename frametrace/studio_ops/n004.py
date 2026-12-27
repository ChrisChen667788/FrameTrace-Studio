from ..production import *
from .v515 import run as evaluate

SPEC = spec(
    "冻结题组与放行",
    "上传无表头的双语 UTF-8 PSV。每行工程类型、目标编号、中文、英文，以竖线分隔。超范围题另计。",
    upload("sheet", "双语题组", ".psv,.txt"),
    text("expected", "已冻结 SHA-256"),
)


def run(ctx, d):
    raw = d["sheet"]
    need(
        isinstance(raw, bytes)
        and len(raw) < 600000
        and hashlib.sha256(raw).hexdigest() == d["expected"].strip().lower(),
        "冻结题组摘要不一致",
    )
    lines = raw.decode("utf-8-sig").splitlines()
    need(1 <= len(lines) <= 500, "题量须在 1 至 500 行")
    records = []
    seen = set()
    for i, line in enumerate(lines, 1):
        cols = line.split("|")
        need(len(cols) == 4, "请核对第 %d 行栏数" % i)
        kind, target, zh, en = [s.strip() for s in cols]
        for lang, s in [("zh", zh), ("en", en)]:
            key = (lang, s.casefold())
            need(key not in seen, "同语种题目重复")
            seen.add(key)
            records.append(
                dict(
                    id=lang + str(i),
                    language=lang,
                    kind=kind,
                    prompt=s,
                    expected=target,
                )
            )
    scored = [x for x in records if x["expected"] != "MISS"]
    first = evaluate(ctx, dict(cases=scored))
    m = json.loads((ctx.out / "utterances.json").read_text())
    hold = [x for x in records if x["expected"] == "MISS"]
    outs = {}
    if hold:
        other = evaluate(ctx, dict(cases=hold))
        outs = other["data"]["languages"]
        (ctx.out / "utterances.json").rename(ctx.out / "outside.json")
    dump(ctx, "utterances.json", m)
    passed = first["data"]["qualified"] and all(
        v["hits"] == v["total"] for v in outs.values()
    )
    payload = dict(frozen=d["expected"], stats=m["stats"], outside=outs, passed=passed)
    dump(ctx, "assessment.json", payload)
    return result(
        ("文本通过 · " if passed else "未达标 · ") + first["summary"],
        m["matrix"],
        ["仅为文本诊断，未执行指令或验证真人语音"],
        **payload,
    )
