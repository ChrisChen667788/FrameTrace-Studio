from ..production import *
import io
from pypdf import PdfReader

SPEC = spec(
    "讲义页内定位",
    "在可信的文字层 PDF 中检索。提供文本基线近似坐标，扫描件转人工复核。",
    upload("pdf", "文字层 PDF", ".pdf"),
    text("query", "原文关键字", "流量"),
)


def locate(raw, key):
    key = expect(key)
    try:
        doc = PdfReader(io.BytesIO(raw), strict=False)
    except Exception as e:
        raise ValueError("PDF 无法读取") from e
    need(
        not doc.is_encrypted and len(doc.pages) <= 120,
        "仅支持未加密且不超过 120 页的 PDF",
    )
    rows = []
    missing = []
    for i, p in enumerate(doc.pages, 1):
        before = len(rows)

        def visit(s, cm, tm, font, size):
            if key in s and len(rows) < 500:
                x, y = tm[4:6]
                rows.append(
                    {
                        "页": i,
                        "基线 X": round(x * cm[0] + y * cm[2] + cm[4], 2),
                        "基线 Y": round(x * cm[1] + y * cm[3] + cm[5], 2),
                        "摘录": s.strip()[:260],
                    }
                )

        full = p.extract_text(visitor_text=visit)
        if not full.strip():
            missing.append(i)
        elif key in full and before == len(rows) and len(rows) < 500:
            rows.append({"页": i, "基线 X": "待定位", "基线 Y": "待定位", "摘录": key})
    need(rows, "未匹配原文，请核查扫描页、分词和关键字")
    return rows, missing


def run(ctx, d):
    rows, gaps = locate(d["pdf"], d["query"])
    dump(
        ctx,
        "citations.json",
        dict(digest=hashlib.sha256(d["pdf"]).hexdigest(), hits=rows, blank=gaps),
    )
    return result(
        f"{len(rows)} 处匹配，最多显示 500 个片段",
        rows,
        [f"无文字页 {gaps}"] if gaps else [],
        missing=gaps,
    )
