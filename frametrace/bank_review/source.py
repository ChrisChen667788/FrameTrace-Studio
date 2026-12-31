"""41. Match Poppler and OCR line boxes in normalized, top-left coordinates.

The trusted import helper is separate from the JSON review, so a request never
selects an executable, filename, or an OCR language pack.
"""

import json
import math
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from ..advisor.cases_core import (
    digest,
    instant,
    integer,
    items,
    need,
    normalize,
    rows,
    sha,
    text,
    token,
)
from .core import code, fields


def bounds(v):
    need(
        type(v) is list
        and len(v) == 4
        and all(type(x) in (int, float) and math.isfinite(x) and 0 <= x <= 1 for x in v)
        and v[0] < v[2]
        and v[1] < v[3],
        "原件框须位于页内并有正面积",
    )
    return v


def overlap(a, b):
    intersection = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(
        0, min(a[3], b[3]) - max(a[1], b[1])
    )
    return intersection / (
        (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - intersection
    )


def locate(d):
    fields(d, "at document lines citations", "decisions")
    doc = d["document"]
    fields(doc, "customer source revision sha256 until")
    expires = instant(doc["until"])
    now = instant(d["at"])
    binding = {k: token(doc[k]) for k in ("customer", "source", "revision")}
    binding["sha256"] = sha(doc["sha256"])
    index = rows(d["lines"])
    by_page = {}
    seen = set()
    for key, row in index.items():
        fields(row, "id page box pdf ocr confidence", "multiple")
        page = integer(row["page"], 1, 120)
        box = bounds(row["box"])
        need((page, *box) not in seen, "同一原件框重复")
        seen.add((page, *box))
        score = row["confidence"]
        need(
            type(score) in (int, float)
            and 0 <= score <= 1
            and type(row.get("multiple", False)) is bool,
            "核对识别置信度或框冲突",
        )
        for k in ("pdf", "ocr"):
            if row[k] is not None:
                text(row[k], 1000)
        by_page.setdefault(page, []).append(key)
    decisions = d.get("decisions", {})
    citations = rows(d["citations"])
    need(
        type(decisions) is dict and decisions.keys() <= citations.keys(),
        "裁决与引文不符",
    )
    links = []
    issues = []
    for cid, quote in citations.items():
        fields(quote, "id page line customer revision source sha256", "frame")
        page = integer(quote["page"], 1, 120)
        phrases = normalize(text(quote["line"], 1000))
        frame = integer(quote["frame"]) if "frame" in quote else None
        need(phrases, "引文无可见内容")
        if any(quote[x] != v for x, v in binding.items()) or expires <= now:
            issues.append({"id": cid, "reason": "过期或原件修订不一致"})
            continue
        matches = [
            key
            for key in by_page.get(page, [])
            if any(
                phrases == normalize(index[key][name] or "") for name in ("pdf", "ocr")
            )
        ]
        candidate = [
            {
                "location": key,
                **{x: index[key][x] for x in ("box", "pdf", "ocr", "confidence")},
            }
            for key in matches
        ]
        # An ambiguous line must invalidate an earlier single-match decision,
        # even if OCR text and geometry happen to stay unchanged.
        ambiguity = [
            c["location"] for c in candidate if index[c["location"]].get("multiple")
        ]
        fingerprint = digest(
            [doc, quote, candidate] + ([ambiguity] if ambiguity else [])
        )
        decision = decisions.get(cid)
        actor = None
        if decision is not None:
            fields(decision, "location box fingerprint reviewer reason until engine")
            selected = token(decision["location"])
            actor = token(decision["reviewer"])
            text(decision["reason"], 200)
            need(
                selected in matches
                and bounds(decision["box"]) == index[selected]["box"],
                "框选与实际命中不符",
            )
            need(
                decision["engine"] in ("pdf", "ocr")
                and normalize(index[selected][decision["engine"]] or "") == phrases,
                "所选读法与引文不符",
            )
            if (
                sha(decision["fingerprint"]) != fingerprint
                or instant(decision["until"]) <= now
            ):
                issues.append(
                    {
                        "id": cid,
                        "reason": "裁决已失效，重新核对",
                        "fingerprint": fingerprint,
                        "candidates": candidate,
                    }
                )
                continue
        else:
            r = index[matches[0]] if len(matches) == 1 else {}
            if (
                not r
                or r.get("multiple")
                or normalize(r["pdf"] or "") != normalize(r["ocr"] or "")
                or r["confidence"] < 0.98
            ):
                issues.append(
                    {
                        "id": cid,
                        "page": page,
                        "reason": "无命中"
                        if not matches
                        else "多处命中或两种读法分歧，待框选",
                        "fingerprint": fingerprint,
                        "candidates": candidate,
                    }
                )
                continue
            selected = matches[0]
        links.append(
            {
                "id": cid,
                "page": page,
                "location": selected,
                "box": index[selected]["box"],
                "frame": frame,
                "input": fingerprint,
                "reviewer": actor,
                "decision": digest(decision) if decision else None,
            }
        )
    return {
        "state": "review" if issues else "located",
        "issues": issues,
        "anchors": links,
        "index": digest([doc, d["lines"]]),
        "signed": False,
    }


def extract_pdf(raw):
    """Offline import for reviewed local PDFs only; no shell/UI subprocess bridge."""
    need(
        type(raw) is bytes and raw.startswith(b"%PDF-") and len(raw) <= 8 * 1024**2,
        "请选择本机 PDF",
    )
    need(
        shutil.which("pdftotext")
        and shutil.which("pdftoppm")
        and shutil.which("swift"),
        "需要 Poppler 和本机 Swift Vision",
    )
    from ..studio_ops.n029 import VISION

    def invoke(argv, source=None):
        try:
            result = subprocess.run(
                argv, check=False, input=source, capture_output=True, timeout=90
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise ValueError("本机识别不可用") from e
        need(
            result.returncode == 0 and len(result.stdout) <= 10000000, "本地提取不完整"
        )
        return result.stdout

    try:
        xml = ET.fromstring(
            invoke(["pdftotext", "-bbox-layout", "-f", "1", "-l", "9", "-", "-"], raw)
        )
    except ET.ParseError as e:
        raise ValueError("PDF 无有效页框") from e
    pages = xml.findall(".//{*}page")
    need(0 < len(pages) <= 8, "每批至多八页")
    result = []
    with tempfile.TemporaryDirectory() as tmp:
        script = Path(tmp) / "ocr.swift"
        script.write_text(
            VISION.replace(
                "r.usesLanguageCorrection = false",
                'r.usesLanguageCorrection = false\nr.recognitionLanguages = ["zh-Hans","en-US"]',
            )
        )
        for i, page in enumerate(pages, 1):
            w, h = map(float, [page.attrib["width"], page.attrib["height"]])
            need(w > 0 and h > 0, "页尺寸异常")
            image = Path(tmp) / "page.png"
            invoke(
                [
                    "pdftoppm",
                    "-singlefile",
                    "-png",
                    "-scale-to",
                    "2200",
                    "-f",
                    str(i),
                    "-l",
                    str(i),
                    "-",
                    str(image.with_suffix("")),
                ],
                raw,
            )
            observed = json.loads(invoke(["swift", str(script), str(image)]))
            need(len(observed) <= 400, "识别行数过多")
            primary = []
            for line in page.findall(".//{*}line"):
                label = " ".join(
                    (v.text or "") for v in line.findall("./{*}word")
                ).strip()
                if not label:
                    continue
                b = bounds(
                    [
                        float(line.attrib[k]) / dim
                        for k, dim in zip(
                            ("xMin", "yMin", "xMax", "yMax"), (w, h, w, h)
                        )
                    ]
                )
                primary.append((label, b))
            need(len(primary) <= 400, "PDF 行数过多")
            candidate = [
                [
                    k
                    for k, r in enumerate(observed)
                    if overlap(box, bounds(r["box"])) >= 0.28
                ]
                for _, box in primary
            ]
            used = set()
            for j, (label, box) in enumerate(primary, 1):
                possible = candidate[j - 1]
                unique = (
                    len(possible) == 1 and sum(possible[0] in a for a in candidate) == 1
                )
                other = observed[possible[0]] if unique else {}
                if unique:
                    used.add(possible[0])
                result.append(
                    {
                        "id": f"P{i}L{j}",
                        "page": i,
                        "box": box,
                        "pdf": label,
                        "ocr": other.get("value"),
                        "confidence": other.get("confidence", 0),
                        "multiple": not unique,
                    }
                )
            for k, r in enumerate(observed):
                if k not in used:
                    result.append(
                        {
                            "id": f"P{i}O{k}",
                            "page": i,
                            "box": r["box"],
                            "pdf": None,
                            "ocr": r["value"],
                            "confidence": r["confidence"],
                            "multiple": True,
                        }
                    )
    return {"sha256": code(raw), "lines": items(result)}
