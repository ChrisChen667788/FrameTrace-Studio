"""Portable offline media preflight and verified, reversible copy.

python -m frametrace.handoff_media scan ORIGINAL --alias studio > old.json
python -m frametrace.handoff_media preview NEW --reference old.json
python -m frametrace.handoff_media copy NEW --reference old.json --digest <preview digest> --out FRESH

This is a local transfer, never a right to publish. Reconnect only files the
operator may already read and copy. Only content-matched media are copied.
"""

import argparse
import hashlib
import json
import os
import shutil
import stat
import tempfile
from pathlib import Path

from .blend_deps import portable_path, validate_paths
from .intake86 import pair
from .production import need
from .receipts import strict

_MEDIA = {
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".exr",
    ".wav",
    ".mp4",
    ".mov",
    ".webm",
    ".srt",
    ".vtt",
    ".glb",
    ".step",
    ".stp",
}


def placeholder(info, name):
    # Darwin SF_DATALESS, Windows OFFLINE, RECALL_ON_OPEN, RECALL_ON_DATA_ACCESS.
    return bool(
        name.casefold().endswith(".icloud")
        or getattr(info, "st_flags", 0) & 0x40000000
        or getattr(info, "st_file_attributes", 0) & (0x1000 | 0x40000 | 0x400000)
    )


def _regular(info):
    return (
        stat.S_ISREG(info.st_mode)
        and not getattr(info, "st_file_attributes", 0) & 0x400
    )


def _identity(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns, info.st_size


def _digest(path, info):
    with path.open("rb") as src:
        need(_identity(info) == _identity(os.fstat(src.fileno())), "打开时文件已改变")
        result = hashlib.file_digest(src, "sha256").hexdigest()
        need(_identity(info) == _identity(os.fstat(src.fileno())), "校验时文件已改变")
    return result


def scan(root, alias):
    root = Path(root)
    need(
        type(alias) is str and alias.isidentifier() and len(alias) <= 48,
        "仅使用介质代号",
    )
    rows = []
    issues = []
    folders = [root]
    visited = 0
    while folders:
        folder = folders.pop()
        visited += 1
        need(visited <= 2000, "目录过多，请分批预检")
        try:
            info = folder.lstat()
            need(
                stat.S_ISDIR(info.st_mode)
                and not getattr(info, "st_file_attributes", 0) & 0x400,
                "目录为链接或不是普通目录",
            )
            if placeholder(info, folder.name):
                issues.append(
                    {"folder": folder.relative_to(root).as_posix(), "state": "云占位"}
                )
                continue
            paths = []
            for p in folder.iterdir():
                paths.append(p)
                need(len(paths) + len(rows) + len(folders) <= 2000, "每批最多 2000 项")
        except OSError as exc:
            issues.append(
                {
                    "folder": folder.relative_to(root).as_posix(),
                    "state": "介质失联"
                    if folder == root and isinstance(exc, FileNotFoundError)
                    else "不可读",
                    "errno": exc.errno,
                }
            )
            continue
        for p in sorted(paths):
            row = {"key": p.relative_to(root).as_posix(), "alias": alias}
            try:
                info = p.lstat()
                if (
                    stat.S_ISDIR(info.st_mode)
                    and not getattr(info, "st_file_attributes", 0) & 0x400
                ):
                    folders.append(p)
                    continue
                row["size"] = info.st_size
                if not _regular(info):
                    row.update(state="隔离")
                elif placeholder(info, p.name):
                    row.update(state="云占位")
                elif not info.st_size:
                    row.update(state="空文件")
                elif p.suffix.lower() not in _MEDIA:
                    row.update(state="隔离")
                else:
                    portable_path(row["key"])
                    row.update(sha256=_digest(p, info), state="已读取")
            except FileNotFoundError:
                row.update(state="不存在")
            except OSError:
                row.update(state="不可读")
            except ValueError:
                row.update(state="需复查")
            rows.append(row)
    rows.sort(key=lambda x: x["key"])
    return {
        "rows": rows,
        "issues": issues,
        "alias": alias,
        "ready": bool(rows)
        and not issues
        and all(r["state"] == "已读取" for r in rows),
    }


def preview(reference, source):
    need(type(reference) is dict and type(source) is dict, "清单格式错误")
    old = reference["rows"]
    need(
        type(old) is list and 0 < len(old) <= 2000 and not reference["issues"],
        "原清单不完整",
    )
    validate_paths(r["key"] for r in old)
    for r in old:
        need(
            r["state"] == "已读取"
            and Path(r["key"]).suffix.lower() in _MEDIA
            and type(r["size"]) is int
            and r["size"] > 0
            and type(r["sha256"]) is str
            and len(r["sha256"]) == 64,
            "原件尚未通过介质盘点",
        )
    report = pair(old, source["rows"])
    report["issues"] = source["issues"]
    report["ready"] = not source["issues"] and all(
        r["target"] for r in report["matches"]
    )
    return report


def _transfer(path, dest, expected):
    info = path.lstat()
    need(
        _regular(info)
        and not placeholder(info, path.name)
        and info.st_size == expected["size"],
        "源件已失联或不一致",
    )
    with path.open("rb") as src, dest.open("xb") as out:
        need(_identity(info) == _identity(os.fstat(src.fileno())), "介质源件变化")
        shutil.copyfileobj(src, out, 1 << 20)
        out.flush()
        os.fsync(out.fileno())
    need(_digest(dest, dest.lstat()) == expected["sha256"], "目标回读与原件指纹不一致")


def transfer(reference, root, out, digest):
    base = Path(root)
    target = Path(out)
    need(
        not target.is_symlink() and not target.exists() and target.parent.is_dir(),
        "仅可另存到未使用的新目录",
    )
    need(not target.resolve().is_relative_to(base.resolve()), "接收端须独立于源目录")
    plan = preview(reference, scan(base, "source"))
    need(plan["ready"] and plan["digest"] == digest, "预检清单已变化或仍缺件")
    required = sum(r["size"] for r in reference["rows"])
    need(
        shutil.disk_usage(target.parent).free >= required + 1024 * 1024,
        "目标空间不足，未写入",
    )
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        stage = Path(work) / "media"
        stage.mkdir(mode=0o700)
        for row, link in zip(reference["rows"], plan["matches"], strict=True):
            path = base / portable_path(link["target"])
            need(
                path.resolve(strict=True).is_relative_to(base.resolve()), "源路径已变化"
            )
            dest = stage / row["key"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            _transfer(path, dest, row)
        need(not target.is_symlink() and not target.exists(), "目标已在使用")
        stage.rename(target)
    return {
        "count": len(reference["rows"]),
        "bytes": required,
        "digest": digest,
        "external_export": False,
    }


def main():
    parser = argparse.ArgumentParser(description="已获准的本机只读预检与另存")
    parser.add_argument("action", choices=["scan", "preview", "copy"])
    parser.add_argument("source", type=Path)
    parser.add_argument("--alias", default="origin")
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--digest")
    opt = parser.parse_args()
    try:
        if opt.action == "scan":
            report = scan(opt.source, opt.alias)
        else:
            need(
                opt.reference and opt.reference.stat().st_size <= 4_000_000,
                "请提供本机原始盘点结果",
            )
            ref = strict(opt.reference.read_bytes())
            if opt.action == "preview":
                report = preview(ref, scan(opt.source, "source"))
            else:
                need(opt.out and opt.digest, "须指定新目录和预检摘要")
                report = transfer(ref, opt.source, opt.out, opt.digest)
    except (TypeError, KeyError, ValueError, OSError) as exc:
        parser.exit(
            2,
            json.dumps(
                {"error": str(exc), "retry": "重新连接介质并预检"}, ensure_ascii=False
            )
            + "\n",
        )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
