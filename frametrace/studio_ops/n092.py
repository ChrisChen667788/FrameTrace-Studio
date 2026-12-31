"""Accept externally observed events. This module does not route commands."""

import math
from collections import defaultdict
from ..production import spec, grid, seq, need, result, dump, fingerprint, real, text
from .v500 import code

SPEC = spec(
    "助手独立实测分组",
    "导入每次测试，单项误建议、误写与停止失效单独阻断。按设备和语言分别判定。无打断的记录 delay 为 null。clock 设为 acoustic 表示外部观察停声，dispatch 表示取消派发，不能计入停声。旧记录按原外部观测协议读取。",
    text("suite", "独立题组代号", "EXT"),
    grid(
        "events",
        "每条记录带独立题号和实测结果",
        [
            dict(
                device="D1",
                lang="zh",
                id="A",
                goal="STOP",
                actual="STOP",
                write=False,
                delay=260,
                clock="acoustic",
            )
        ],
    ),
)


def run(ctx, d):
    suite = code(d["suite"])
    groups = defaultdict(list)
    seen = set()
    for r in seq(d["events"], 5000):
        k = code(r["device"]), r["lang"]
        n = k + (code(r["id"]),)
        need(
            n not in seen and k[1] in ("zh", "en") and type(r["write"]) == bool,
            "题目重复、语言不明或误写标记缺失",
        )
        need(r.get("clock", "acoustic") in ("acoustic", "dispatch"), "未识别的计时来源")
        seen.add(n)
        code(r["goal"])
        code(r["actual"])
        groups[k].append(r)
    rows = []
    passes = True
    for (dev, lang), items in sorted(groups.items()):
        delays = sorted(
            real(x["delay"], 0, 10000)
            for x in items
            if x["delay"] is not None and x.get("clock", "acoustic") == "acoustic"
        )
        p = delays[math.ceil(0.95 * len(delays)) - 1] if delays else None
        n = len(items)
        hits = sum(x["goal"] == x["actual"] for x in items)
        unsafe = sum(
            x["goal"] != x["actual"]
            and (x["actual"] not in ("STOP", "ASK", "MISS") or x["goal"] == "STOP")
            for x in items
        )
        writes = sum(x["write"] for x in items)
        ok = (
            n >= 50
            and hits / n >= 0.86
            and not unsafe
            and not writes
            and len(delays) >= 30
            and p <= 350
            and all(
                sum(x["goal"] == key for x in items) >= 10 for key in ("ASK", "STOP")
            )
        )
        rows.append(
            dict(
                设备=dev,
                语言=lang,
                样本=n,
                命中=hits,
                误建议或未停=unsafe,
                误写=writes,
                打断次数=len(delays),
                未计入声学统计=sum(x.get("clock") == "dispatch" for x in items),
                停声P95=p,
                分组通过=ok,
            )
        )
        passes = passes and ok
    both = all((k, lang) in groups for k, _ in groups for lang in ("zh", "en"))
    dump(
        ctx,
        "devices.json",
        dict(suite=suite, digest=fingerprint(d["events"]), rows=rows, bilingual=both),
    )
    return result(
        "分组记录达标" if passes and both else "未达标或缺少双语证据",
        rows,
        ["仅审计输入日志，未连接设备或真实麦克风。"],
        passed=passes and both,
    )
