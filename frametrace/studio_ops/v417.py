from .v400 import spec, field, require, clean, dump
from .. import media
from html import escape

SPEC = spec(
    "复课题库校订",
    "首次录入绑定原文与修订。回导之前生成的题库时会检查旧条目和答案指纹。",
    field(
        "questions",
        "镜头题库",
        [
            dict(
                id="Q01",
                shot="S01",
                question="本镜的原始依据是什么？",
                answer="参见本镜所引原文。",
            )
        ],
        "json",
    ),
)


def render(rows, answer):
    doc = [
        '<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><title>镜证教学</title><style>body{max-width:860px;margin:3em auto;padding:1em;font:17px/1.7 system-ui;color:#152637}section{break-inside:avoid;border-bottom:1px solid #ccc;padding:1em 0}small{color:#086754}</style>',
        "<h1>" + ("教师核对册" if answer else "学员练习单") + "</h1>",
    ]
    for row in rows:
        doc.append(
            f"<section><small>{escape(row['id'])}　{escape(row['shot'])}</small><h2>{escape(row['question'])}</h2>"
        )
        if answer:
            doc.append(f"<p>{escape(row['answer'])}</p><p>{escape(row['quote'])}</p>")
        else:
            doc.append(
                "<p>________________________________________________________________</p>"
            )
        doc.append("</section>")
    return "".join(doc) + "</html>"


def run(ctx, d):
    questions = d["questions"]
    require(
        isinstance(questions, list) and 1 <= len(questions) <= 100,
        "请录入 1 至 100 道题目",
    )
    shots = {s.id: s for s in ctx.project.shots}
    rows = []
    seen = set()
    for q in questions:
        require(isinstance(q, dict), "题目应为对象")
        uid, shot, prompt, answer = [
            clean(q.get(k), n)
            for k, n in [("id", 32), ("shot", 8), ("question", 260), ("answer", 500)]
        ]
        require(uid not in seen and shot in shots, "题号重复或未知镜头")
        seen.add(uid)
        s = shots[shot]
        key = media._key(ctx.pid, ctx.v, uid, shot, prompt, answer, s.quote, s.source)
        require(
            "key" not in q or q["key"] == key, "答案、原句或修订变化，须复核并重新制题"
        )
        rows.append(
            dict(
                id=uid,
                shot=shot,
                question=prompt,
                answer=answer,
                quote=s.quote,
                key=key,
            )
        )
    dump(ctx, "quiz.json", rows)
    for audience in ["student", "teacher"]:
        (ctx.out / (audience + ".html")).write_text(
            render(rows, audience == "teacher"), encoding="utf8"
        )
    return dict(
        summary=f"{len(rows)} 题 · R{ctx.v} · 师生分卷",
        rows=[
            {"题号": x["id"], "依据": x["shot"], "问题": x["question"]} for x in rows
        ],
        data=dict(key=media._key(rows), count=len(rows)),
        warnings=["教师卷和题库含答案与摘录，请分开保管。"],
    )
