from ..production import *
from .n017 import previous, slug
from .n023 import current
import html

SPEC = spec(
    "分受众核稿包",
    "输出同一来源的课程核稿 Markdown 和反查表。内部受限结论按条移除，任一待裁决项阻断本课程。",
    text("course", "课程", "教学"),
    option("audience", "核稿受众", "内部", "公开"),
)


def safe(s):
    return html.escape(s).replace("[", "&#91;").replace("]", "&#93;").replace("\n", " ")


def run(ctx, d):
    a, b = current(ctx)
    r = previous(ctx, "n023")
    need(
        r["graph"] == b["signature"] and date.fromisoformat(r["until"]) >= date.today(),
        "换版或过期，请重新裁决",
    )
    course = slug(d["course"])
    pub = d["audience"]
    need(pub in ["内部", "公开"], "未知受众")
    rows = []
    notes = []
    removed = 0
    for t in b["bindings"].values():
        if t["course"] != course:
            continue
        k = t["claim"]
        dec = r["decisions"][k]
        need(dec["use"] != "保留", "课程含待裁决结论")
        if pub == "公开" and dec["audience"] != "公开":
            removed += 1
            continue
        ref = a["targets"][k]
        anchor = ref["hits"][0]
        line = dict(
            镜号=t["shot"],
            结论=k,
            类型=dec["use"],
            页码=anchor["page"],
            行号=anchor["line"],
            摘录=ref["quote"],
        )
        rows.append(line)
        notes.append(
            f"## {t['shot']} · {k} · {dec['use']}\n\n{safe(ref['quote'])}\n\n> 据 {a['source']} {a['rev']} 第 {anchor['page']} 页第 {anchor['line']} 行"
        )
    need(rows, "课程不存在或当前受众无可用内容")
    body = f"# {course} · {pub}核稿候选\n\n" + "\n\n".join(notes)
    (ctx.out / "lecture.md").write_text(body)
    dump(
        ctx,
        "citation.json",
        dict(source=a["sha256"], rev=a["rev"], rows=rows, removed=removed),
    )
    return result(
        f"{len(rows)} 处引文 · 已裁剪 {removed} 条",
        rows,
        ["对外签发前须复核分发权。"],
        removed=removed,
        graph=b["signature"],
    )
