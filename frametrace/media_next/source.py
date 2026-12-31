"""Self-contained per-shot edit kit. No supplied path, script, or native binary is executed."""

import io
import json
import re
import zipfile

from ..advisor.datafilm import boolean, check, code, digest, index, text
from ..power_review.common import artifact, binary, sha256
from .build import render_card

REQUIRED = {
    "plate": "png",
    "native": "bin",
    "license": "txt",
    "movie": "mov",
    "captions": "srt",
    "review": "json",
}


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()


def kit(d):
    issues = []
    entries = {}
    draft = boolean(d["draft"])
    shots = index(d["shots"], hi=30)
    check(len({k.lower() for k in shots}) == len(shots), "镜号大小写冲突")
    retain = code(d["previous"])
    revision = code(d["revision"])
    check(revision != retain, "新旧修订须不同")
    records = {}
    waiting = []
    for k, r in shots.items():
        if r.get("movie") == "diagnostic":
            import base64

            from .audio import _diagnostic

            check(
                draft and r["pins"].get("movie") == "diagnostic", "诊断片只允许导出草稿"
            )
            movie = _diagnostic()
            sheet = json.loads(binary(r["review"]))
            check(
                not boolean(sheet["listened"])
                and sheet["movie"] == "diagnostic"
                and sha256(binary(r["review"])) == r["pins"]["review"],
                "诊断片不得标作已听审",
            )
            review = encode({**sheet, "movie": sha256(movie)})
            r = {
                **r,
                "movie": base64.b64encode(movie).decode(),
                "review": base64.b64encode(review).decode(),
                "pins": {**r["pins"], "movie": sha256(movie), "review": sha256(review)},
            }
        check(re.fullmatch("C[0-9]{3}", k), "请用 C001 格式")
        if set(r["pins"]) != REQUIRED.keys():
            issues.append(k + "/pins 清单不完整")
        for field, ext in REQUIRED.items():
            path = f"{k}/{field}.{ext}"
            if not r.get(field):
                issues.append(path + " 缺失")
                continue
            # Allow larger masters within the existing total request and ZIP
            # limits. Long-form projects use the local streaming path.
            raw = binary(r[field], 16_000_000 if field == "movie" else 4_000_000)
            if sha256(raw) != r["pins"].get(field):
                issues.append(path + " 摘要不符")
            entries[path] = raw
            if field == "movie" and raw[4:8] != b"ftyp":
                issues.append(path + " 容器头错误")
            if field == "review":
                sheet = json.loads(raw)
                if not boolean(sheet["listened"]):
                    waiting.append(k)
                if (
                    sheet["revision"] != revision
                    or (not draft and not sheet["listened"])
                    or sheet["movie"] != r["pins"].get("movie")
                    or sheet["script"] != digest([r["caption"], r["page"]])
                ):
                    issues.append(path + " 修订、脚本、母带或听审不符")
            if field == "license":
                text(raw.decode(), 512)
            if field == "captions" and "-->" not in raw.decode():
                issues.append(path + " 字幕格式")
        if not r.get("plate"):
            continue
        entries[k + "/cover.svg"] = render_card(r)
        entries[k + "/script.md"] = f"[{k} / p.{r['page']}] {r['caption']}\n".encode()
        records[k] = {"caption": r["caption"], "page": r["page"], "source": r["pins"]}
    if issues:
        return {"issues": issues, "active": retain, "artifacts": []}
    entries["records.json"] = encode(records)
    entries["offline.txt"] = (
        "python -m frametrace.media_next.restore source.zip\n仅复建封面，依赖预装的同版镜证和 Pillow。未执行外来脚本。\n".encode()
    )
    manifest = {
        "schema": "source/1",
        "revision": revision,
        "files": {path: sha256(raw) for path, raw in entries.items()},
    }
    entries["manifest.json"] = encode(manifest)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        for name, raw in sorted(entries.items()):
            z.writestr(zipfile.ZipInfo(name), raw)
    raw = output.getvalue()
    covers = rebuild(raw)
    return {
        "issues": [],
        "active": "draft" if draft else "review",
        "pending_listen": waiting,
        "previous": retain,
        "manifest": manifest,
        "rebuilt": {k: sha256(v) for k, v in covers.items()},
        "archive": sha256(raw),
        "artifacts": [artifact("source.zip", "application/zip", raw)],
    }


def rebuild(raw):
    import base64

    check(len(raw) <= 48_000_000, "源包过大")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = set(z.namelist())
        check(len(names) == len(z.namelist()) <= 300, "条目重名或过多")
        check(
            all(i.compress_type == zipfile.ZIP_STORED for i in z.infolist()),
            "仅接收原始存储源包",
        )
        manifest = json.loads(z.read("manifest.json"))
        check(manifest["schema"] == "source/1", "未知清单")
        files = manifest["files"]
        check(names == set(files) | {"manifest.json"}, "清单不一致")
        for path, sig in files.items():
            check(sha256(z.read(path)) == sig, f"{path} 文件变化")
        records = json.loads(z.read("records.json"))
        check(type(records) is dict and 1 <= len(records) <= 30, "镜头记录缺失")
        expected = {"manifest.json", "records.json", "offline.txt"}
        out = {}
        for k, r in records.items():
            check(re.fullmatch(r"C[0-9]{3}", k), "镜号错误")
            for field, ext in REQUIRED.items():
                path = f"{k}/{field}.{ext}"
                expected.add(path)
                check(files.get(path) == r["source"][field], path + " 缺失或源件变化")
            expected.update({k + "/cover.svg", k + "/script.md"})
            img = base64.b64encode(z.read(k + "/plate.png")).decode()
            card = render_card({**r, "plate": img})
            check(card == z.read(k + "/cover.svg"), "封面重建不一致")
            out[k] = card
        check(expected == names, "源包内容不匹配")
        return out
