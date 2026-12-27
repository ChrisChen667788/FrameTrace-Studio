"""Read task-level CMM measurements. This is not a calibration or conformity certificate."""

import csv
import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, localcontext
from hashlib import sha256
from io import StringIO

from ..production import expect, iso, need, seq


def measurements(model, position):
    header = model["header"]
    p = model["profile"]["box"]
    out = {}

    def add(code, value, dev, authority="drawing"):
        lo, hi = dev if isinstance(dev, list) else [-dev, dev]
        out[code] = {
            "nominal_mm": value,
            "lower_mm": round(value + lo, 9),
            "upper_mm": round(value + hi, 9),
            "authority": authority,
        }

    add("BODY.T", header["thickness"], header["thickness_tol"])
    for h in model["features"]:
        k = h["id"]
        x, y = [round((h["box"][i] + h["box"][i + 2]) / 2 - p[i], 9) for i in range(2)]
        add(k + ".X", x, position["xy_tol_mm"], position["source"])
        add(k + ".Y", y, position["xy_tol_mm"], position["source"])
        if "d" in h:
            add(k + ".D", h["d"], h["deviation"], h["source"])
        else:
            add(k + ".W", round(h["w"], 9), h["tol"])
            add(k + ".H", round(h["h"], 9), h["tol"])
        if not h["through"]:
            add(k + ".DEPTH", h["depth"], h["depth_tol"])
    need(all(v["lower_mm"] < v["upper_mm"] for v in out.values()), "检验单精度不足")
    return out


FIELDS = ["session", "serial", "characteristic", "unit", "value"]
BUDGET = {
    "k": 2,
    "independent": True,
    "terms": [
        {
            "name": "calibration",
            "u_mm": "0.0006",
            "sensitivity": 1,
            "source": "DEMO-CERT",
        },
        {
            "name": "repeatability",
            "u_mm": "0.0008",
            "sensitivity": 1,
            "source": "DEMO-RR",
        },
    ],
}


def sample(source, template):
    cert = b"Synthetic calibration record. No equipment measured."
    f = StringIO()
    w = csv.writer(f)
    w.writerow(FIELDS)
    for name, v in source["dimensions"].items():
        w.writerow(
            [
                "DEMO-RUN",
                "DEMO-SERIAL",
                name,
                "mm",
                "" if template else round((v["lower_mm"] + v["upper_mm"]) / 2, 9),
            ]
        )
    raw = f.getvalue().encode()
    trace = {
        "session": "DEMO-RUN",
        "serial": "DEMO-SERIAL",
        "program": "DEMO-PROGRAM-01",
        "machine": "DEMO-CMM-00",
        "operator": "DEMO-OPERATOR",
        "lab": "DEMO-LAB",
        "certificate": "DEMO-CERT",
        "certificate_sha256": sha256(cert).hexdigest(),
        "csv_sha256": sha256(raw).hexdigest(),
        "step_sha256": source["report"]["step_sha256"],
        "approval": source["id"],
        "calibrated_at": "2025-01-02T12:00:00+08:00",
        "expires_at": "2025-07-01T00:00:00+08:00",
        "measured_at": "2025-05-02T11:55:00+08:00",
        "datum": source["position"]["datum"],
        "budgets": {k: BUDGET for k in source["dimensions"]},
    }
    return raw, cert, trace


def number(x):
    need(
        type(x) in (str, int, float)
        and re.fullmatch(r"[+-]?\d{1,9}(?:\.\d{1,12})?", str(x)),
        "数值须为十进制定点数",
    )
    try:
        return Decimal(str(x))
    except InvalidOperation as exc:
        raise ValueError("数值无效") from exc


def uncertainty(budget):
    need(
        type(budget) == dict
        and set(budget) == {"k", "independent", "terms"}
        and budget["independent"] is True,
        "仅适用于确认互不相关的标准不确定度分量",
    )
    k = number(budget["k"])
    need(1 <= k <= 10, "覆盖因子范围 1–10")
    variance = Decimal(0)
    names = set()
    for t in seq(budget["terms"], 32):
        need(
            type(t) == dict and set(t) == {"name", "source", "sensitivity", "u_mm"},
            "分量字段不完整",
        )
        name = expect(t["name"])
        expect(t["source"])
        u = number(t["u_mm"])
        c = number(t["sensitivity"])
        need(name not in names and u > 0 and c != 0, "分量重复、缺失或无效")
        variance += (u * c) ** 2
        names.add(name)
    need({"calibration", "repeatability"} <= names, "请提供校准与重复性分量")
    return k, variance.sqrt()


def inspect(source, raw, cert, trace):
    need(
        type(trace) == dict
        and set(trace)
        == {
            "session",
            "serial",
            "program",
            "machine",
            "operator",
            "lab",
            "certificate",
            "certificate_sha256",
            "csv_sha256",
            "step_sha256",
            "approval",
            "calibrated_at",
            "expires_at",
            "measured_at",
            "datum",
            "budgets",
        },
        "计量元数据不完整或含多余字段",
    )
    need(
        0 < len(raw) <= 1024 * 1024 and 0 < len(cert) <= 20 * 1024 * 1024,
        "CSV 限 1 MiB，证书限 20 MiB",
    )
    for key in (
        "session",
        "serial",
        "program",
        "machine",
        "operator",
        "lab",
        "certificate",
        "datum",
        "measured_at",
        "calibrated_at",
        "expires_at",
    ):
        need(expect(trace[key]) == trace[key], "元数据前后不能带空格")
    need(trace["datum"] == source["position"]["datum"], "基准不一致")
    need(
        trace["certificate_sha256"] == sha256(cert).hexdigest()
        and trace["csv_sha256"] == sha256(raw).hexdigest(),
        "证书或测量结果指纹不符",
    )
    need(
        trace["step_sha256"] == source["report"]["step_sha256"]
        and trace["approval"] == source["id"],
        "签认件或 STEP 已过期",
    )
    at = iso(trace["measured_at"])
    need(
        iso(trace["calibrated_at"]) <= at < iso(trace["expires_at"])
        and at <= datetime.now(UTC),
        "测量时校准过期、未生效或测量在未来",
    )
    plan = source["dimensions"]
    need(
        type(trace["budgets"]) == dict and set(trace["budgets"]) == set(plan),
        "每个特性均须提供任务级不确定度预算",
    )
    report = {}
    try:
        rows = csv.reader(StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        need(next(rows, None) == FIELDS, "CSV 表头不匹配")
        for row in rows:
            need(len(row) == len(FIELDS), "CSV 列数不符")
            session, serial, key, unit, v = row
            need(
                session == trace["session"]
                and serial == trace["serial"]
                and unit == "mm",
                "混入不同仪器批次、工件序列或计量单位",
            )
            need(key in plan and key not in report, "未知或重复特性")
            with localcontext() as ctx:
                ctx.prec = 54
                x = number(v)
                ref = plan[key]
                lo = Decimal(str(ref["lower_mm"]))
                hi = Decimal(str(ref["upper_mm"]))
                k, u = uncertainty(trace["budgets"][key])
                U = k * u
                state = (
                    "within"
                    if x - U >= lo and x + U <= hi
                    else "outside"
                    if x + U < lo or x - U > hi
                    else "uncertain"
                )
                report[key] = dict(
                    **ref,
                    actual_mm=v,
                    k=str(k),
                    uc_mm=str(u),
                    expanded_mm=str(U),
                    interval_mm=[str(x - U), str(x + U)],
                    state=state,
                )
    except csv.Error as exc:
        raise ValueError("测量 CSV 损坏") from exc
    need(
        set(report) == set(plan),
        "缺少特性 " + ",".join(sorted(set(plan) - set(report))),
    )
    return report
