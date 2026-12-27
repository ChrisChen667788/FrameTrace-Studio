from .v200 import form, field, nums, need, dump
from .. import cad
import io, json, re
from xml.etree import ElementTree as ET

SPEC = form(
    "矢量尺寸摘取",
    "读取中文标签、显式单位和镜证 SVG 的标称字段。扫描件仍须人工录入。",
    field(
        "drawing",
        "上传 PDF 或 SVG，可选",
        "file",
        None,
        accept=".pdf,.svg",
        required=False,
    ),
    field(
        "text",
        "无文件时读取这段文字",
        "textarea",
        "单位 mm\n外径 Ø140　中心孔直径 64\n厚度 16　分度圆直径 108\n安装孔直径 11 安装孔数量 8",
    ),
)


def run(ctx, d):
    raw = d.get("drawing")
    pages = [d["text"]]
    meta = {}
    issues = []
    if raw:
        need(len(raw) <= 6_000_000, "文件过大，限 6 MB")
        try:
            if raw.startswith(b"%PDF-"):
                from pypdf import PdfReader

                pdf = PdfReader(io.BytesIO(raw))
                need(len(pdf.pages) <= 20 and not pdf.is_encrypted)
                pages = [p.extract_text() or "" for p in pdf.pages]
            else:
                text = raw.decode("utf-8-sig")
                need("<!DOCTYPE" not in text and "<!ENTITY" not in text)
                doc = ET.fromstring(text)
                need(doc.tag.split("}")[-1] == "svg")
                pages = [
                    "\n".join(
                        "".join(node.itertext())
                        for node in doc.iter()
                        if node.tag.split("}")[-1] == "text"
                    )
                ]
                for node in doc.iter():
                    if node.attrib.get("id") == "frametrace-dimensions":
                        need(not meta)
                        meta = cad.validate(json.loads(node.text))
        except Exception as e:
            raise ValueError("请用可信 UTF-8 SVG 或不超过 20 页的未加密文字 PDF") from e
    keys = set(ctx.project.params) - {"kind", "unit"}
    vals = {}
    rows = []

    def collect(i, key, n):
        nums(n, 0.001, 99999)
        if key in vals and vals[key] != n:
            issues.append(cad.NAMES[key] + "多值冲突")
        vals[key] = n
        rows.append({"页码": i, "标注": cad.NAMES[key], "标称": n})

    if meta:
        need(meta["kind"] == ctx.project.params["kind"], "所选项目与图纸族不一致")
        for k in sorted(keys):
            collect("图源数据", k, meta[k])
    for i, t in enumerate(pages, 1):
        need(len(t) <= 200000, "单页文字过长")
        if not t.strip():
            issues.append(f"第 {i} 页无文字层")
        if (not meta and "mm" not in t and "毫米" not in t) or re.search(
            r"英寸|(?i:\bin\b|cm\b)|厘米", t
        ):
            issues.append(f"第 {i} 页单位待核对")
        for k in sorted(keys):
            for m in re.finditer(
                cad.NAMES[k]
                + r"\s*[:：=]?\s*[ΦØ⌀]?\s*([0-9]{1,5}(?:\.[0-9]{1,4})?)(?![0-9.])",
                t,
            ):
                val = float(m[1])
                collect(i, k, int(val) if val.is_integer() else val)
                need(len(rows) < 500, "请拆分多张标注")
    for k in sorted(keys - vals.keys()):
        issues.append("缺少" + cad.NAMES[k])
    dump(ctx, "candidates.json", dict(fields=vals, issues=issues, source=rows))
    return dict(
        summary=f"提取 {len(vals)} 个标称字段 · {len(issues)} 个待核项",
        rows=rows,
        warnings=issues + ["仅提取候选值。未计算比例、识别扫描文字、方向及公差。"],
        data=dict(fields=vals, issues=issues, complete=not issues),
    )
