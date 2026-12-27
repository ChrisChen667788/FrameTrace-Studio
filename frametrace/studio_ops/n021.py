from ..production import *

"""Source spans with normalized offsets or real Poppler word boxes."""
import subprocess, shutil, xml.etree.ElementTree as ET
from .n017 import sha, slug

DEMO = "热侧流量依照题设保持不变。\n冷侧入口为 30 °C。吸热功率为 20 kW，热容流率为 1 kW/K。\n冷侧出口温度为 50 °C。"
SPEC = spec(
    "可回查原文锚点",
    "PDF 提取版面词框，纯文本保留页、行及字符偏移，扫描页显式待核。可在文本中插入换页符。",
    text("customer", "客户代号", "DEMO"),
    text("source", "来源代号", "B03"),
    text("rev", "来源版本", "A"),
    upload("file", "可信文字 PDF 或 UTF-8 文稿", ".pdf,.md,.txt", False),
    area("body", "无附件时使用的原文", DEMO),
    grid(
        "claims",
        "结论 ID 与唯一定位短语",
        [
            {"id": "C01", "quote": "冷侧入口为 30 °C"},
            {"id": "C02", "quote": "冷侧出口温度为 50 °C"},
        ],
    ),
)


def lines(raw):
    need(1 <= len(raw) <= 12 * 1024**2, "来源不能为空，单份最多 12 MiB")
    if raw.startswith(b"%PDF"):
        need(shutil.which("pdftotext"), "本机缺少 pdftotext，改用逐页文本或先做 OCR")
        proc = subprocess.run(
            ["pdftotext", "-f", "1", "-l", "121", "-bbox-layout", "-", "-"],
            input=raw,
            capture_output=True,
            timeout=30,
        )
        need(
            not proc.returncode and len(proc.stdout) <= 20000000, "PDF 不可读或版面过大"
        )
        try:
            doc = ET.fromstring(proc.stdout)
        except ET.ParseError as e:
            raise ValueError("PDF 版面未能定位") from e
        pages = doc.findall(".//{*}page")
        need(0 < len(pages) <= 120, "请提交 1–120 页的材料")
        for i, p in enumerate(pages, 1):
            yield (
                i,
                [
                    (
                        j,
                        [
                            (
                                x.text or "",
                                [
                                    float(x.get(k))
                                    for k in ("xMin", "yMin", "xMax", "yMax")
                                ],
                            )
                            for x in ln.findall("./{*}word")
                        ],
                    )
                    for j, ln in enumerate(p.findall(".//{*}line"), 1)
                ],
            )
    else:
        try:
            s = raw.decode("utf-8-sig")
        except UnicodeError as e:
            raise ValueError("文稿需要 UTF-8 编码") from e
        need(
            "\x00" not in s and len(s) <= 600000 and s.count("\f") < 120,
            "文稿格式异常或过长",
        )
        for i, p in enumerate(s.split("\f"), 1):
            yield i, [(j, [(line, None)]) for j, line in enumerate(p.splitlines(), 1)]


def locate(raw, claims):
    targets = {}
    for r in seq(claims, 100):
        key = slug(r["id"])
        need(key not in targets, "结论标识重复")
        targets[key] = dict(quote=expect(r["quote"], 240), hits=[])
    blank = []
    count = 0
    for p, ls in lines(raw):
        found = False
        for j, words in ls:
            line = "".join(a for a, b in words)
            if not line.strip():
                continue
            found = True
            count += len(line)
            need(count <= 600000, "文稿过长，请分章定位")
            pdf = words[0][1] is not None
            offsets = [(idx, b) for idx, (w, b) in enumerate(words) for _ in w]
            for r in targets.values():
                term = r["quote"].replace(" ", "") if pdf else r["quote"]
                start = 0
                while term and len(r["hits"]) < 2:
                    a = line.find(term, start)
                    if a < 0:
                        break
                    end = a + len(term)
                    start = a + 1
                    boxes = [b for _, b in offsets[a:end] if b]
                    box = (
                        [
                            min(t[0] for t in boxes),
                            min(t[1] for t in boxes),
                            max(t[2] for t in boxes),
                            max(t[3] for t in boxes),
                        ]
                        if boxes
                        else None
                    )
                    r["hits"].append(dict(page=p, line=j, start=a, end=end, box_pt=box))
        if not found:
            blank.append(p)
    return targets, blank


def run(ctx, d):
    raw = d["file"] or expect(d["body"], 400000).encode()
    targets, blank = locate(raw, d["claims"])
    record = dict(
        customer=slug(d.get("customer", "DEMO")),
        source=slug(d["source"]),
        rev=slug(d["rev"]),
        sha256=sha(raw),
        targets=targets,
        blank=blank,
    )
    record["signature"] = fingerprint(record)
    rows = []
    for k, r in targets.items():
        a = r["hits"]
        rows.append(
            dict(
                结论=k,
                短语=r["quote"],
                定位=f"第 {a[0]['page']} 页 · 行 {a[0]['line']}"
                if len(a) == 1
                else "多处重名"
                if a
                else "未找到",
            )
        )
    dump(ctx, "source-map.json", record)
    return result(
        f"{sum(len(x['hits']) == 1 for x in targets.values())} / {len(targets)} 唯一定位",
        rows,
        [f"无文字页 {blank}，请转人工核对"] if blank else [],
        source_hashes=[record["sha256"]],
        **record,
    )
