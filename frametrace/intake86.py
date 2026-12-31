"""Read-only local inventory and transactional logical relinks. No implicit hydration."""

import argparse, hashlib, os, json, sqlite3, stat, struct, re, subprocess
from pathlib import Path
from contextlib import closing
from .production import need, compact, fingerprint
from .studio_ops.n017 import members
import xml.etree.ElementTree as ET


def office(files):
    pages = []
    fonts = set()
    warnings = []
    external = 0
    hidden_parts = []
    active = False
    for name, b in files:
        if name.lower().endswith(("vbaproject.bin", ".exe", ".js")):
            active = True
            warnings.append("活动内容已隔离")
        if not name.endswith((".xml", ".rels")):
            continue
        need(
            b"<!DOCTYPE" not in b.upper() and b"<!ENTITY" not in b.upper(),
            "禁止外部实体",
        )
        try:
            root = ET.fromstring(b)
        except ET.ParseError as err:
            raise ValueError("文档 XML 无法读取") from err
        external += sum(e.get("TargetMode") == "External" for e in root.iter())
        for e in root.iter():
            if e.get("typeface"):
                fonts.add(e.get("typeface")[:100])
        # Conversion can reveal hidden text in Word, even when the viewer
        # suppresses it. Include style, header and spreadsheet flags.
        hidden = root.get("show", "1").casefold() in ("false", "0", "off") or any(
            (
                el.tag.split("}")[-1] in ("vanish", "webHidden", "specVanish")
                and not any(
                    k.split("}")[-1] == "val" and v.casefold() in ("0", "false", "off")
                    for k, v in el.attrib.items()
                )
            )
            or el.get("state", "").casefold() in ("hidden", "veryhidden")
            or el.get("hidden", "").casefold() in ("1", "true", "on")
            for el in root.iter()
        )
        if hidden:
            hidden_parts.append(name)
        if re.fullmatch(
            r"ppt/slides/slide\d+\.xml|word/document\.xml|xl/worksheets/sheet\d+\.xml",
            name,
        ):
            text = "".join(
                e.text or "" for e in root.iter() if e.tag.split("}")[-1] in ("t", "v")
            )
            pages.append(
                dict(
                    part=name,
                    hidden=hidden,
                    characters=len(text),
                    missing="�" in text or "□" in text,
                )
            )
    if hidden_parts:
        warnings.append("含隐藏页或隐藏文字")
    if any(x["missing"] for x in pages):
        warnings.append("可疑缺字，请比对渲染页")
    if external:
        warnings.append("存在外链，未读取外部目标")
    return dict(
        parts=pages,
        fonts=sorted(fonts),
        external=external,
        warnings=warnings,
        hidden_parts=hidden_parts,
        quarantine=bool(hidden_parts or active or not pages),
    )


def metadata(name, raw):
    ext = Path(name).suffix.lower()
    if ext in (".docx", ".pptx", ".xlsx"):
        return office(members(raw))
    if ext in (".step", ".stp"):
        s = raw.decode("latin1")
        return dict(
            length_units=sorted(
                set(re.findall(r"SI_UNIT\s*\(\s*([^,]{1,22})\s*,\s*\.METRE\.", s))
            ),
            conversion=len(re.findall(r"CONVERSION_BASED_UNIT\s*\(", s)),
            external=len(re.findall(r"EXTERNALLY_DEFINED|DOCUMENT_FILE", s)),
        )
    if ext == ".glb":
        need(
            len(raw) > 20 and raw[:4] == b"glTF" and raw[16:20] == b"JSON",
            "二进制模型头错误",
        )
        n = struct.unpack_from("<I", raw, 12)[0]
        need(n <= len(raw) - 20, "模型描述不完整")
        manifest = json.loads(raw[20 : 20 + n])
        refs = [
            x["uri"]
            for x in manifest.get("images", []) + manifest.get("buffers", [])
            if "uri" in x and not x["uri"].startswith("data:")
        ]
        return dict(unit="m", links=refs[:500], external=len(refs))
    if ext == ".blend":
        return dict(script="隔离", unit="需在可信环境读取", links="未执行")
    return {}


def scan(root, alias):
    root = Path(root)
    need(root.is_dir() and not root.is_symlink(), "介质失联或目录不可用")
    rows = []
    for parent, dirs, files in os.walk(
        root, followlinks=False, onerror=lambda err: (_ for _ in ()).throw(err)
    ):
        for name in sorted(
            files + [d for d in dirs if (Path(parent) / d).is_symlink()]
        ):
            path = Path(parent) / name
            row = dict(key=path.relative_to(root).as_posix(), alias=alias)
            rows.append(row)
            try:
                info = path.lstat()
                row["size"] = info.st_size
                if not stat.S_ISREG(info.st_mode):
                    row.update(state="隔离")
                    continue
                if getattr(info, "st_flags", 0) & 0x40000000 or name.endswith(
                    ".icloud"
                ):
                    row.update(state="云占位")
                    continue
                if not info.st_size:
                    row.update(state="空文件")
                    continue
                with path.open("rb") as f:
                    row["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
                    f.seek(0)
                    row["meta"] = (
                        metadata(name, f.read(32 * 1024**2))
                        if info.st_size <= 32 * 1024**2
                        else dict(warning="大文件仅校验字节")
                    )
                now = path.stat()
                need(
                    (now.st_size, now.st_mtime_ns, now.st_ino)
                    == (info.st_size, info.st_mtime_ns, info.st_ino),
                    "读取时文件变化",
                )
                row.update(
                    state="隔离"
                    if row["meta"].get("quarantine")
                    or (
                        path.suffix.lower() in (".docx", ".xlsx", ".pptx")
                        and "quarantine" not in row["meta"]
                    )
                    or path.suffix.lower()
                    in (".blend", ".exe", ".js", ".sh", ".py", ".command")
                    else "已读取"
                )
            except (ValueError, TypeError, AttributeError, KeyError):
                row.update(state="格式待核")
            except FileNotFoundError:
                row.update(state="不存在")
            except OSError:
                row.update(state="不可读")
    return rows


def pair(old, new):
    out = []
    for row in old:
        eq = [
            n
            for n in new
            if n["state"] == row["state"] == "已读取" and n["sha256"] == row["sha256"]
        ]
        same = [n for n in eq if n["key"] == row["key"]]
        match = same or eq
        out.append(
            dict(
                key=row["key"],
                target=match[0]["key"] if len(match) == 1 else None,
                alias=match[0]["alias"] if len(match) == 1 else None,
                state="唯一匹配"
                if len(match) == 1
                else "重名副本"
                if match
                else "同名异件"
                if any(n["key"] == row["key"] for n in new)
                else "缺失或隔离",
            )
        )
    return dict(matches=out, digest=fingerprint([old, new, out]))


def transact(dbfile, sequence, baseline=None, preview=None, expected=None):
    with closing(sqlite3.connect(dbfile)) as db, db:
        db.execute("begin immediate")
        db.execute(
            "create table if not exists bindings(seq integer primary key,body text,previous int)"
        )
        rev = db.execute("select coalesce(max(seq),0) from bindings").fetchone()[0]
        need(rev == sequence, "映射已被其他窗口更新")
        if preview:
            need(
                preview["digest"] == expected
                and preview["matches"]
                and all(i["target"] for i in preview["matches"]),
                "预演已变化或存在未解决的缺件",
            )
            if not rev:
                db.execute(
                    "insert into bindings values(0,?,null)", (compact(baseline),)
                )
            body = compact(preview["matches"])
            parent = rev
        else:
            r = db.execute(
                "select b.body,b.previous from bindings a join bindings b on a.previous=b.seq where a.seq=?",
                (rev,),
            ).fetchone()
            need(r, "没有可撤销的映射")
            body, parent = r
        db.execute("insert into bindings values(?,?,?)", (rev + 1, body, parent))
        return dict(seq=rev + 1, active=json.loads(body))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("directory", nargs="?")
    p.add_argument("--alias", default="资料盘")
    p.add_argument("--baseline", type=Path)
    p.add_argument("--confirm")
    p.add_argument("--ledger")
    p.add_argument("--seq", type=int, default=0)
    p.add_argument("--undo", action="store_true")
    a = p.parse_args()
    if a.undo:
        need(a.ledger, "提供映射库")
        data = transact(a.ledger, a.seq)
    else:
        data = scan(a.directory, a.alias)
        if a.baseline:
            old = json.loads(a.baseline.read_text())
            data = pair(old, data)
            if a.confirm:
                need(a.ledger, "提供映射库")
                data = transact(a.ledger, a.seq, old, data, a.confirm)
    print(json.dumps(data, ensure_ascii=False, indent=2))
