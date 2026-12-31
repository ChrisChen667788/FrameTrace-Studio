"""Read-only industrial evidence preflight. No grade or client-provided flag grants rights."""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date

from . import desk
from .pipeline_registry.guard import clean, need

GRADES = {
    "analogue": "同型示意",
    "vendor": "厂商说明",
    "site": "现场外观",
    "drawing": "设计图纸",
    "asbuilt": "竣工图纸",
    "inspection": "内部检查",
    "measurement": "现场实测",
    "nameplate": "实物铭牌",
    "acceptance": "验收记录",
}
POLICY = {
    "exterior": {"site", "asbuilt"},
    "installed": {"acceptance", "nameplate"},
    "internal": {"asbuilt", "inspection"},
    "parameter": {"measurement", "nameplate"},
    "principle": {"analogue", "vendor", "asbuilt", "inspection"},
    "design": {"drawing", "asbuilt"},
}
_MESSAGES = {
    "no_source": "请补充主张对应的依据编号",
    "missing": "清单中没有这个来源",
    "equipment": "设备号不同，不能代作目标设备的证据",
    "revision": "资料修订与目标修订不一致",
    "grade": "这种资料不足以支持所选主张",
    "analogue": "同型图片只可说明原理，不能作为现场实装依据",
    "exterior": "外观图片不能证明内部结构",
    "text": "讲稿包含与主张不符的断言，请拆分并补充依据",
    "anchor": "请补充有效页码和行号",
    "digest": "请用原件的 SHA-256 关联现有许可",
    "conflict": "同一原件存在冲突的设备、修订或来源类别",
    "date": "来源不在有效期内",
    "concept": "概念图与生成候选不得作为现场证据，请回查原件",
    "rights": "本项目未取得该原件的有效展示许可",
    "revoked": "原件的展示许可已撤回",
    "expired": "原件的展示许可已过期",
}
_INSTALL = re.compile(
    "实装|已(?:经)?(?:完成)?安装|现场安装了|安装到位|现场装有|现场使用|现场采用|已投用|"
    "实际安装|现场配备|已投运|正在使用|实际使用|已经投入|已投入(?:使用|运行|生产)|已配置|已装配|验收通过"
)
_INTERNAL = re.compile("内部结构|内部装有|内部采用|内置|内部配置|内部设有|内部构造")
_MEASURE = re.compile("实际测得|测量结果|实测|检测值|现场测值")


def _id(value):
    need(
        type(value) is str
        and re.fullmatch(r"[\w][\w.-]{0,63}", value)
        and ".." not in value,
        "请使用简短设备、修订或证据代号",
    )
    return value


def _rows(rows, required, optional, low, high):
    need(type(rows) is list and low <= len(rows) <= high, "请检查来源或主张数量")
    output = {}
    for row in rows:
        need(
            type(row) is dict and required <= row.keys() <= required | optional,
            "证据单字段无效",
        )
        key = _id(row["id"])
        need(key not in output, "记录编号重复")
        output[key] = row
    return output


def _day(value):
    if type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise ValueError("请使用有效的 YYYY-MM-DD 日期")


def _access(db, pid, hashes, today):
    # v102 permissions are global by digest. Read the latest event first,
    # then check its project. Missing tables are an empty ledger, never created here.
    if (
        not hashes
        or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='rights_log'"
        ).fetchone()
    ):
        return {}
    values = {}
    keys = sorted(hashes)
    placeholders = ",".join("?" for _ in keys)
    for row in db.execute(
        f"""SELECT sha,pid,scope,until FROM rights_log WHERE id IN (
            SELECT max(id) FROM rights_log WHERE sha IN ({placeholders}) GROUP BY sha)""",
        keys,
    ):
        if row["pid"] != pid:
            continue
        if row["scope"] == "撤回":
            status = "revoked"
        elif row["scope"] != "允许展示":
            status = "rights"
        elif _day(row["until"]) < today:
            status = "expired"
        else:
            status = None
        values[row["sha"]] = status
    return values


def _date_issue(row, today):
    since = _day(row["since"]) if row.get("since") else date.min
    until = _day(row["until"]) if row.get("until") else date.max
    return not since <= today <= until


def _text_conflict(claim, text):
    # Flag obvious attempts to relabel an assertion. Never infer that the
    # remaining prose has been verified against the underlying attachment.
    return any(
        kind != claim and pattern.search(text)
        for kind, pattern in (
            ("installed", _INSTALL),
            ("internal", _INTERNAL),
            ("parameter", _MEASURE),
        )
    )


def _check(source, claim, request, conflicts, permissions, today):
    if source is None:
        return ["missing"]
    codes = []
    kind = source["kind"]
    if kind not in POLICY[claim]:
        if kind == "analogue":
            codes.append("analogue")
        elif kind == "site" and claim == "internal":
            codes.append("exterior")
        else:
            codes.append("grade")
    for name in ("equipment", "revision"):
        if request[name] != source[name]:
            codes.append(name)
    if _date_issue(source, today):
        codes.append("date")
    if any(
        type(source.get(key)) is not int or not 1 <= source[key] <= 1_000_000
        for key in ("page", "line")
    ):
        codes.append("anchor")
    sha = source.get("sha256")
    if not sha:
        codes.append("digest")
    elif sha in conflicts:
        codes.append("conflict")
    elif block := permissions.get(sha, "rights"):
        codes.append(block)
    return codes


def _markdown(request, claims, rows):
    # Keep all user prose in literal indented blocks. Only emit a complete
    # review draft. It is never a proof of permission or a manufacturing sign-off.
    lines = [
        "# 设备讲稿 · 待人工核对",
        "",
        f"设备 {request['equipment']} · 修订 {request['revision']}",
        "",
        "来源等级和页行由录入人声明。展示许可按本次检查时间核对，交付前须再次复核。",
    ]
    for row in rows:
        label = " · 原理示意" if row["illustrative"] else ""
        lines.extend(
            ["", f"## {row['id']}{label}", "", "    " + claims[row["id"]]["text"], ""]
        )
        for anchor in row["anchors"]:
            lines.append(
                f"- {anchor['id']} · {anchor['grade']} · 第 {anchor['page']} 页第 {anchor['line']} 行 · SHA-256 {anchor['sha256']}"
            )
    return "\n".join(lines) + "\n"


def review(db, pid, request):
    clean(request, 256 * 1024)
    need(
        type(request) is dict
        and set(request) == {"equipment", "revision", "sources", "claims"},
        "需要设备、修订、来源和主张",
    )
    _id(request["equipment"])
    _id(request["revision"])
    sources = _rows(
        request["sources"],
        {"id", "kind", "equipment", "revision"},
        {"page", "line", "sha256", "since", "until"},
        0,
        200,
    )
    claims = _rows(request["claims"], {"id", "claim", "text", "refs"}, set(), 1, 100)
    identity = defaultdict(set)
    today = date.today()
    for source in sources.values():
        key = source["kind"]
        need(type(key) is str and key in GRADES, "未知来源类别")
        _id(source["equipment"])
        _id(source["revision"])
        sha = source.get("sha256", "")
        need(
            type(sha) is str and (not sha or re.fullmatch("[a-f0-9]{64}", sha)),
            "原件摘要格式不正确",
        )
        if sha:
            identity[sha].add((key, source["equipment"], source["revision"]))
        for field in ("since", "until"):
            if field in source and source[field] != "":
                _day(source[field])
    conflicts = {sha for sha, data in identity.items() if len(data) > 1}
    from .photo_library import blocked_hashes

    permissions = _access(db, pid, identity, today)
    for sha in blocked_hashes(db, pid, identity):
        permissions[sha] = "concept"
    rows = []
    for key, item in claims.items():
        claim = item["claim"]
        text = item["text"]
        refs = item["refs"]
        need(type(claim) is str and claim in POLICY, "未知主张类型")
        need(
            type(text) is str
            and text.isprintable()
            and 0 < len(text.strip())
            and len(text) <= 600,
            "每项主张请填写 1–600 字单行讲稿",
        )
        need(
            type(refs) is list
            and len(refs) <= 32
            and len({_id(v) for v in refs}) == len(refs),
            "请勿重复引用同一来源",
        )
        accepted = []
        rejected = []
        issues = []
        anchors = []
        # Scanned Chinese text often includes spaces between characters.
        # Keep the literal transcript unchanged in the human review draft.
        wording = "".join(text.split())
        mismatch = _text_conflict(claim, wording)
        if not refs:
            issues.append(
                {"ref": "", "code": "no_source", "reason": _MESSAGES["no_source"]}
            )
        for ref in refs:
            src = sources.get(ref)
            codes = _check(src, claim, request, conflicts, permissions, today)
            # A rated value on a nameplate does not establish the operating value.
            if (
                src
                and src["kind"] == "nameplate"
                and claim == "parameter"
                and _MEASURE.search(wording)
            ):
                codes.append("grade")
            if mismatch:
                codes.insert(0, "text")
            if codes:
                rejected.append(ref)
                issues.extend(
                    {"ref": ref, "code": code, "reason": _MESSAGES[code]}
                    for code in codes
                )
            else:
                accepted.append(ref)
                anchors.append(
                    {k: src[k] for k in ("id", "kind", "page", "line", "sha256")}
                    | {"grade": GRADES[src["kind"]]}
                )
        rows.append(
            {
                "id": key,
                "accepted": accepted,
                "rejected": rejected,
                "illustrative": claim == "principle",
                "issues": issues,
                "anchors": anchors,
            }
        )
    blocked = any(item["issues"] for item in rows)
    return {
        "state": "blocked" if blocked else "review",
        "claims": rows,
        "verified": False,
        "manufacturing_approved": False,
        "sent": False,
        "checked_on": today.isoformat(),
        "markdown": "" if blocked else _markdown(request, claims, rows),
    }


def _current(db, pid, v):
    desk.current(db, pid, v)
    need(
        not db.execute(
            "SELECT 1 FROM desk_archive WHERE pid=? AND archived=1", (pid,)
        ).fetchone(),
        "归档工程需先恢复",
    )


def mount(app, get_store):
    prefix = "/api/director/{pid}/{v}/evidence"

    @app.get(prefix + "/sample")
    def example(pid: str, v: int):
        with get_store().tx() as db:
            _current(db, pid, v)
        return {
            "equipment": "P01",
            "revision": "R2",
            "sources": [
                {
                    "id": "photo",
                    "kind": "analogue",
                    "equipment": "P01",
                    "revision": "R2",
                    "page": 2,
                    "line": 3,
                }
            ],
            "claims": [
                {
                    "id": "C01",
                    "claim": "installed",
                    "refs": ["photo"],
                    "text": "演示矿区现场实装了该设备。",
                }
            ],
        }

    @app.post(prefix)
    def check(pid: str, v: int, body: dict):
        with get_store().tx() as db:
            _current(db, pid, v)
            return review(db, pid, body)
