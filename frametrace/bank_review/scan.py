"""49. Scan student handoff candidates by ordinal, never logging matched values."""

import io
import json
import subprocess
import tempfile
from pathlib import Path

from ..advisor import cases_bank as legacy
from ..advisor.cases_core import enum, integer, items, need, sha, text
from .core import code, decode, fields, flat, parse

KINDS = ("filename", "thumbnail", "attachment", "qr", "caption", "transcript", "ocr")
VISION = r"""
import Vision
import Foundation
import ImageIO
let url = URL(fileURLWithPath: CommandLine.arguments[1])
let handler = VNImageRequestHandler(url:url, options:[:])
let qr = VNDetectBarcodesRequest()
let ocr = VNRecognizeTextRequest()
ocr.recognitionLevel = .accurate
ocr.usesLanguageCorrection = false
ocr.recognitionLanguages = ["zh-Hans", "en-US"]
try handler.perform([qr,ocr])
let codes = (qr.results ?? []).compactMap{$0.payloadStringValue}
let lines = (ocr.results ?? []).compactMap{$0.topCandidates(1).first?.string}
print(String(data:try JSONEncoder().encode(["qr":codes,"ocr":lines]),encoding:.utf8)!)
"""


def vision(raw):
    """Optional offline desktop import; this executable is never started by the API."""
    from PIL import Image

    need(
        type(raw) is bytes
        and raw.startswith(b"\x89PNG\r\n\x1a\n")
        and len(raw) <= 4 * 1024**2,
        "限本地 PNG",
    )
    try:
        with Image.open(io.BytesIO(raw)) as image:
            need(
                image.width * image.height <= 12000000 and image.n_frames == 1,
                "请拆分图片",
            )
            image.verify()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "frame.png"
            path.write_bytes(raw)
            r = subprocess.run(
                ["swift", "-", str(path)],
                check=False,
                input=VISION.encode(),
                capture_output=True,
                timeout=90,
            )
            need(
                r.returncode == 0 and len(r.stdout) < 256 * 1024,
                "识别失败，需要人工复核",
            )
            result = parse(r.stdout)
            return {"source_sha": code(raw), **result}
    except (OSError, subprocess.TimeoutExpired, Image.DecompressionBombError) as exc:
        raise ValueError("本地识别不可用") from exc


def scan(d):
    fields(d, "items private")
    private = [flat(text(p, 256)) for p in items(d["private"], 64, empty=True)]
    need(all(private), "私有词表含空值")

    def restricted(s):
        return bool(legacy._MARKER.search(s) or any(p in s for p in private))

    found = []
    gaps = []
    streams = {}
    seen = set()
    for i, entry in enumerate(items(d["items"], 128), 1):
        fields(entry, "kind data", "source_sha readout time_ms")
        kind = enum(entry["kind"], KINDS)
        raw = decode(entry["data"])
        position = {"index": i, "kind": kind}
        if "time_ms" in entry:
            position["time_ms"] = integer(entry["time_ms"])
        seen.add(kind)
        if kind in ("thumbnail", "qr", "transcript", "ocr"):
            supplied = entry.get("readout")
            if not supplied or sha(entry.get("source_sha")) != code(raw):
                gaps.append(position)
                continue
            words = "".join(text(s, 4096) for s in items(supplied))
        else:
            need(
                "readout" not in entry and "source_sha" not in entry,
                "文本材料须直接检查原始字节",
            )
            try:
                words = raw.decode("utf-8-sig")
            except UnicodeError:
                gaps.append(position)
                continue
            if any(ord(ch) < 32 and ch not in "\n\t\r" for ch in words):
                gaps.append(position)
                continue
            if words.lstrip().startswith(("{", "[")):
                try:
                    words = json.dumps(parse(words), ensure_ascii=False)
                except (ValueError, RecursionError):
                    gaps.append(position)
        normalized = flat(words)
        if not normalized:
            gaps.append(position)
            continue
        # Keep a bounded suffix across adjacent cues of the same channel.
        joined = streams.get(kind, "") + normalized
        if restricted(joined):
            found.append(position)
            joined = ""
        streams[kind] = joined[-256:]
    for k in KINDS:
        if k not in seen:
            gaps.append({"kind": k})
    return {
        "state": "quarantine" if found else "review" if gaps else "screened",
        "issues": found + gaps,
        "matches": found,
        "unscanned": gaps,
        "count": len(d["items"]),
        "release": False,
        "scope": "文本原件与绑定摘要的转写，未验证转写完整性",
    }
