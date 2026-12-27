"""Bind successive test logs to the same local release archive. Never publish."""

import hashlib
from datetime import datetime, timezone
from ..receipts import strict
from ..readiness import report
from .v500 import code, positive
from .v518 import scan
from .n097 import digest
from ..production import spec, text, upload, need, result, dump, seq, fingerprint, iso

SPEC = spec(
    "同构建两轮回归决策",
    "上传同一构建的发行包与两份独立回归记录，同时核对本修订最近的三组试点、行业真值和盲评记录。只生成内部报告。",
    upload("archive", "源代码包", ".zip"),
    upload("first", "第一轮 JSON", ".json"),
    upload("second", "第二轮 JSON", ".json"),
    text("owner", "撤回负责人"),
    text("scope", "拟开放模块代号", "core"),
)


def run(ctx, d):
    h = hashlib.sha256(d["archive"]).hexdigest()
    risks = scan(d["archive"])
    owner = code(d["owner"])
    scope = code(d["scope"])
    reports = []
    rows = []
    prev = None
    for field in ("first", "second"):
        blob = d[field]
        need(blob and len(blob) <= 2000000, "回归日志须在 2 MB 内")
        obj = strict(blob)
        need(obj["build"] == h and obj["scope"] == scope, "构建或范围变化，须重做两轮")
        start = iso(obj["start"])
        end = iso(obj["end"])
        need(
            datetime.now(timezone.utc) >= end > start and (not prev or start > prev),
            "时间冲突",
        )
        prev = end
        run = positive(obj["run"])
        deps = digest(obj["dependencies"])
        platform = code(obj["platform"])
        entries = {}
        for x in seq(obj["tests"], 10000):
            k = code(x["id"])
            need(
                k not in entries and x["status"] in ("pass", "fail", "skipped"),
                "重复用例或未知结果",
            )
            entries[k] = x["status"]
        identity = fingerprint([deps, platform, sorted(entries)])
        if reports:
            need(
                identity == reports[0]["identity"] and run == reports[0]["run"] + 1,
                "依赖、平台、用例变化或不是连续两轮",
            )
        reports.append(
            dict(run=run, identity=identity, log=hashlib.sha256(blob).hexdigest())
        )
        rows.append(
            dict(
                项目=f"回归 {run}",
                通过=all(x == "pass" for x in entries.values()),
                样本=len(entries),
            )
        )
    rows.append(dict(项目="源包静态检查", 通过=not risks, 样本=len(risks)))
    for op, title in [("n097", "三组试点"), ("n098", "行业真值"), ("n099", "同题对照")]:
        r = ctx.latest(op)
        data = r.get("data", {}) if r else {}
        rows.append(
            dict(
                项目=title,
                通过=bool(data.get("build") == h and data.get("passed")),
                证据=fingerprint(r) if r else "缺失",
            )
        )
    local_ok = all(x["通过"] for x in rows[:3])
    basis = fingerprint([owner, h, scope, platform, reports, rows[:3]])
    suite = fingerprint(sorted(entries))
    checks = report(ctx, h, basis)
    approved_suite = False
    if getattr(ctx, "store", None):
        import os
        from pathlib import Path

        if os.environ.get("FT_TRUST_FILE"):
            t = strict(Path(os.environ["FT_TRUST_FILE"]).read_bytes())
            approved_suite = (
                t.get("project") == ctx.pid
                and t.get("build") == h
                and t.get("suite") == suite
                and t.get("dependencies") == deps
            )
    rows.append(dict(项目="独立核准测试清单", 通过=approved_suite, 样本=len(entries)))
    rows.extend(checks)
    gate = (
        "延后"
        if any(not x["通过"] for x in rows[:3])
        else "限本机"
        if not all(x["通过"] for x in rows)
        else "提交人工发行审查"
    )
    info = dict(
        owner=owner,
        build=h,
        scope=scope,
        platform=platform,
        logs=reports,
        suite=suite,
        basis=basis,
        rows=rows,
        gate=gate,
        public=False,
    )
    dump(ctx, "decision.json", info)
    return result(
        gate,
        rows,
        ["仅核对导入记录，独立证据、许可、用例覆盖和上线审批仍须人工复查。"],
        build=h,
        basis=basis,
        passed=local_ok and approved_suite,
        independent=sum(x["通过"] for x in checks),
        gate=gate,
        public=False,
    )
