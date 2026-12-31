"""Data-only triage. Never resolves external links or executes an uploaded project."""

import base64
import hashlib
import re
import struct

from ..industrial_review.common import fields, items, need, number, outcome
from ..receipts import strict


def _step(blob):
    # Replace strings/comments before collecting unit declarations. Mere text in
    # a product label should not become a dimensional instruction.
    text = blob.decode("latin1")
    need(
        text.lstrip().startswith("ISO-10303-21;") and "END-ISO-10303-21;" in text,
        "STEP 头尾不完整",
    )
    units = set()
    links = []
    tokens = re.sub(
        r"/\*.*?\*/|'(?:[^']|'')*'",
        lambda m: " " if m.group()[0] == "/" else "''",
        text,
        flags=re.DOTALL,
    )
    tokens = re.sub(r"\s+", "", tokens.upper())
    for entity in tokens.split(";"):
        if "EXTERNALLY_DEFINED" in entity or "EXTERNAL_SOURCE(" in entity:
            links.append("step_external")
        if "LENGTH_UNIT()" in entity:
            match = re.search(r"SI_UNIT\((\$|\.\w+\.),\.METRE\.\)", entity)
            if match:
                units.add(
                    {"$": "m", ".MILLI.": "mm", ".CENTI.": "cm", ".MICRO.": "um"}.get(
                        match[1], "unknown"
                    )
                )
            else:
                units.add("unknown")
    return sorted(units), links, []


def _glb(blob):
    need(len(blob) >= 20, "GLB 头过短")
    magic, ver, total = struct.unpack_from("<4sII", blob)
    need(magic == b"glTF" and ver == 2 and total == len(blob), "GLB 头错误")
    cursor = 12
    chunks = []
    while cursor < total:
        need(cursor + 8 <= total and len(chunks) < 2, "GLB 块顺序异常")
        size, tag = struct.unpack_from("<I4s", blob, cursor)
        cursor += 8
        need(
            size % 4 == 0
            and cursor + size <= total
            and tag == (b"JSON" if not chunks else b"BIN\0"),
            "GLB 块长度不符",
        )
        chunks.append(blob[cursor : cursor + size])
        cursor += size
    doc = strict(chunks[0])
    need(doc["asset"]["version"] == "2.0", "仅支持 GLB2")
    links = []
    for key in ("images", "buffers"):
        for i, record in enumerate(items(doc.get(key, []), 4096, 0)):
            need(type(record) is dict, "GLB 资源格式错误")
            if "uri" in record:
                need(type(record["uri"]) is str, "外链类型错误")
                links.append(f"{key}[{i}]")
            elif key == "buffers":
                length = record["byteLength"]
                need(
                    i == 0
                    and len(chunks) == 2
                    and type(length) is int
                    and 0 < length <= len(chunks[1]) <= length + 3,
                    "内嵌缓存长度错误",
                )
    return (
        ["m"],
        links,
        ["unknown_extension"]
        if doc.get("extensionsUsed") or doc.get("extensionsRequired")
        else [],
    )


def inspect_asset(d):
    fields(d, "format data_b64")
    need(type(d["data_b64"]) is str and len(d["data_b64"]) <= 4_000_000, "文件过大")
    blob = base64.b64decode(d["data_b64"], validate=True)
    kind = d["format"]
    if kind == "step":
        units, links, risks = _step(blob)
    elif kind == "glb":
        units, links, risks = _glb(blob)
    elif kind == "blender-manifest":
        data = fields(strict(blob), "schema system scale references scripts drivers")
        need(data["schema"] == "ft-blend-inventory/1", "清单版本不符")
        units = (
            [str(number(data["scale"], 1e-8)) + " m/BU"]
            if data["system"] in ("METRIC", "IMPERIAL")
            else []
        )
        links = []
        for ref in items(data["references"], 4096, 0):
            need(
                type(ref) is str and re.fullmatch("[a-f0-9]{64}", ref), "仅接受路径摘要"
            )
            links.append(ref)
        risks = [k for k in ("scripts", "drivers") if number(data[k], 0) > 0]
    else:
        raise ValueError("仅接受 STEP、GLB 或脱敏 Blender 清单")
    issues = []
    if len(units) != 1 or "unknown" in units:
        issues.append("长度单位混用或未识别")
    if links:
        issues.append("需复核外链")
    if risks:
        issues.append("存在脚本、驱动或未知扩展，保持隔离")
    return outcome(
        issues,
        units=units,
        links=links,
        risks=risks,
        quarantined=True,
        source=hashlib.sha256(blob).hexdigest(),
        scope="声明级静态盘点。未展开引用、未认证来源。原生工程仅接收本机独立导出的清单。",
    )
