"""Traceable, conservative, task-specific inspection screening."""

import json

from ..geometry_next.inspection import inspect, sample
from ..production import digest, dump, fingerprint, need, result, spec, upload
from .n017 import previous
from .x213 import source

SPEC = spec(
    "计量 · 证书与不确定度",
    "x213 签认实体。导入 CSV、校准证书原件与元数据 JSON，校验证书指纹与有效期、批号、基准、逐特性不确定度。三项留空仅在内置示例生效。不能据此认证制造精度。",
    upload("csv", "CMM 标量结果 CSV", ".csv", False),
    upload("certificate", "仪器校准证书原件 · 仅核对摘要", ".pdf,.json", False),
    upload("trace", "计量元数据与预算", ".json", False),
    kind="cad",
)


def strict(pairs):
    d = dict(pairs)
    need(len(d) == len(pairs), "计量元数据包含重复键")
    return d


def run(ctx, d):
    a = source(ctx)
    b = previous(ctx, "x213")
    need(b["approved"] and b["candidate"] == a["id"], "需签认当前三视图")
    need(
        digest(ctx.file("x213", "registered.step")) == b["report"]["step_sha256"]
        and digest(ctx.file("x213", "registered.glb")) == b["mesh_sha256"],
        "实体或网格文件已变化",
    )
    files = [d.get(k) for k in ("csv", "certificate", "trace")]
    if all(f is None for f in files) and a["sample"]:
        raw, cert, trace = sample(b, False)
    else:
        need(
            all(files) and len(files[2]) <= 2_000_000,
            "需同时提供三个文件，元数据限 2 MB",
        )
        raw, cert, blob = files
        trace = json.loads(blob, object_pairs_hook=strict)
        if not a["sample"]:
            need(
                type(trace) == dict
                and not any(
                    str(trace.get(k)).upper().startswith("DEMO-")
                    for k in [
                        "lab",
                        "machine",
                        "session",
                        "serial",
                        "certificate",
                        "operator",
                        "program",
                    ]
                ),
                "请替换所有演示身份",
            )
    report = inspect(b, raw, cert, trace)
    if not a["sample"]:
        need(
            all(
                not t["source"].strip().upper().startswith("DEMO-")
                for item in trace["budgets"].values()
                for t in item["terms"]
            ),
            "请替换所有演示不确定度来源",
        )
    within = all(v["state"] == "within" for v in report.values())
    data = {
        "trace": trace,
        "report": report,
        "trace_sha256": fingerprint(trace),
        "within": within,
        "sample": a["sample"],
        "certificate_authenticity": "unverified",
        "manufacturing_approved": False,
    }
    dump(ctx, "cmm-screen.json", data)
    title = "演示 · " if a["sample"] else "外部数据 · "
    return result(
        title + ("抽检区间在限内" if within else "隔离 · 存在超限或不确定项"),
        [
            {
                "特性": k,
                "实测_mm": r["actual_mm"],
                "扩展不确定度_mm": r["expanded_mm"],
                "初筛": {"outside": "超限", "uncertain": "不确定", "within": "限内"}[
                    r["state"]
                ],
            }
            for k, r in report.items()
        ],
        [
            "证书真实性、人员身份、计量溯源链和预算适用性未获第三方核验。结论限所列特性，不是制造精度认证。"
        ],
        **data,
    )
