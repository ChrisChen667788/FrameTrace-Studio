"""One-use proposals. Replaying history always recomputes against the current project."""

from tempfile import TemporaryDirectory
from pathlib import Path
import json, secrets, re
from types import SimpleNamespace
from ..projects import Project, validate_change
from ..production import compact, need, expect, fingerprint
from ..studio_ops import n090
from .collab import now, check_project, sha, code, positive


def spoken(phrase):
    # Restricted Mandarin numeral grammar. Ambiguous colloquial shortcuts must be typed.
    text = expect(phrase)

    def convert(match):
        number = (
            match[0]
            .replace("两", "二")
            .translate(str.maketrans("零一二三四五六七八九", "0123456789"))
        )
        integer, _, dec = number.partition("点")
        need(
            re.fullmatch(
                r"(?:[1-9]百(?:[1-9]十[1-9]?|0[1-9])?|[1-9]?十[1-9]?|[0-9])", integer
            ),
            "请用数字确认数值",
        )
        total = 0
        for symbol, factor in (("百", 100), ("十", 10)):
            if symbol in integer:
                tok, integer = integer.split(symbol)
                total += int(tok or "1") * factor
        need("点" not in number or re.fullmatch(r"[0-9]{1,6}", dec), "小数请重新确认")
        return str(total + int(integer or "0")) + ("." + dec if dec else "")

    text = re.sub(r"[零一二三四五六七八九十百两点]+", convert, text)
    text = re.sub(r"(?i)\b(millimeters?|millimetres?)\b", "mm", text)
    text = re.sub(r"(?i)\b(centimeters?|centimetres?)\b", "cm", text)
    return (
        text.strip(" 。.")
        .replace("，改为", "改为")
        .replace("，更正为", "更正为")
        .replace("，改成", "改成")
    )


def action(store, pid, v, op, d):
    pid, v = code(pid), positive(v)
    window = code(d["window"])
    with store.tx() as db:
        db.execute("""create table if not exists assistant86(pid text, rev int,win text,cursor text,nonce text unique,
         digest text,expires int,status text,proposal text,stamp int,phrase text)""")

        def dismiss():
            db.execute(
                "update assistant86 set status='dismissed' where win=? and pid=? and status='pending'",
                (window, pid),
            )

        if op == "dismiss":
            dismiss()
            return dict(dismissed=True)
        project = check_project(db, ("", pid, v))
        if op == "history":
            return [
                dict(
                    id=r[0],
                    rev=r[1],
                    proposal=json.loads(r[2]),
                    status="expired" if r[3] == "pending" and r[4] <= now() else r[3],
                    executable=False,
                )
                for r in db.execute(
                    "select rowid,rev,proposal,status,expires from assistant86 where pid=? order by rowid desc limit 100",
                    (pid,),
                )
            ]
        need(op in ("preview", "apply", "replay"), "助手操作类型错误")
        cursor = code(d["cursor"])
        if op == "replay":
            r = db.execute(
                "select proposal from assistant86 where pid=? and rowid=?",
                (pid, positive(d["id"])),
            ).fetchone()
            need(r, "无历史建议")
            original = json.loads(r[0])
            need(
                original["object"] == d["focus"] and original["field"] == d["param"],
                "对象或字段不同，请重新预演",
            )
            d = dict(d, phrase=str(original["after"]) + original["unit"])
        phrase = spoken(d["phrase"])
        with TemporaryDirectory() as t:
            result = n090.run(
                SimpleNamespace(out=Path(t), pid=pid, v=v, project=project),
                dict(d, window=window, phrase=phrase),
            )["data"]
        proposal = result["proposal"]
        digest = fingerprint([result["digest"], cursor, phrase])
        if op != "apply":
            dismiss()
            token = secrets.token_hex(24)
            expires = now() + 120
            db.execute(
                "insert into assistant86 values(?,?,?,?,?,?,?,'pending',?,?,?)",
                (
                    pid,
                    v,
                    window,
                    cursor,
                    sha(token.encode()),
                    digest,
                    expires,
                    compact(proposal),
                    now(),
                    sha(phrase.encode()),
                ),
            )
            return dict(
                nonce=token,
                proposal=proposal,
                digest=digest,
                expires=expires,
                phrase=phrase,
            )
        need(digest == d["digest"], "对象、光标或窗口变化，请重新预演")
        k = sha(expect(d["nonce"], 48).encode())
        check = db.execute(
            "update assistant86 set status='applied' where nonce=? and pid=? and rev=? and win=? and cursor=? and digest=? and expires>? and status='pending'",
            (k, pid, v, window, cursor, digest, now()),
        )
        need(check.rowcount == 1, "提案已失效或已执行")
        obj = project.model_dump()
        obj["params"][proposal["field"]] = proposal["after"]
        updated = validate_change(project, Project.model_validate(obj))
        nv = store.save_tx(db, pid, v, updated, "人工确认助手提案 " + proposal["field"])
        dismiss()
        return dict(v=nv, field=proposal["field"])
