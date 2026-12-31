"""Offline receiver for internal V301 bundles. Use an independently trusted receipt."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

from frametrace.blend_bundle import LIMIT, MIB, digest
from frametrace.blend_takeover import process
from frametrace.production import need


def load(path, limit):
    need(
        not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= limit,
        "未找到普通文件或超出接收上限",
    )
    with path.open("rb") as stream:
        content = stream.read(limit + 1)
    need(len(content) <= limit, "读取时文件大小变化")
    return content


def read_receipt(path):
    def unique(pairs):
        obj = dict(pairs)
        need(len(obj) == len(pairs), "回执存在重复键，无法确认可信摘要")
        return obj

    origin = json.loads(load(path, 256 * 1024), object_pairs_hook=unique)
    need(
        type(origin) is dict
        and origin.get("internal_only") is True
        and origin.get("state") == "review"
        and origin.get("reopened") is True,
        "请使用出包或另存副本时单独交付的原始回执",
    )
    expected = origin.get("manifest_sha256")
    need(
        type(expected) is str and re.fullmatch("[0-9a-f]{64}", expected),
        "原回执缺少可信清单摘要",
    )
    return origin


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["audit", "recover", "reopen", "edit", "retexture", "verify-texture"],
    )
    parser.add_argument("archive", type=Path)
    parser.add_argument(
        "--receipt", type=Path, required=True, help="出包者另行交付的可信 receipt.json"
    )
    parser.add_argument("--out", type=Path, required=True, help="新的内部复验目录")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--label")
    parser.add_argument(
        "--texture", type=Path, help="替换原有 Face 表面，使用无元数据的单帧 RGB PNG"
    )
    parser.add_argument(
        "--consent", action="store_true", help="确认原包和新贴图均已授权内部交接"
    )
    parser.add_argument("--source", type=Path, help="改贴之前的原包")
    parser.add_argument("--source-receipt", type=Path, help="改贴之前的可信回执")
    parser.add_argument(
        "--expected-texture",
        type=Path,
        help="与发送方原定图片逐字节核对，仅用于 verify-texture",
    )
    args = parser.parse_args(argv)
    if args.expected_texture is not None and args.action != "verify-texture":
        parser.error("只有 verify-texture 支持 --expected-texture")
    if (args.action == "verify-texture") != (args.source is not None) or (
        args.action == "verify-texture"
    ) != (args.source_receipt is not None):
        parser.error("仅 verify-texture 需要同时提供 --source 和 --source-receipt")
    if (args.action == "retexture") != (args.texture is not None) or (
        args.action == "retexture"
    ) != args.consent:
        parser.error("仅 retexture 需要同时提供 --texture 和 --consent")
    if (args.action == "edit") != (args.label is not None) or (
        args.action == "recover"
    ) != (args.backup is not None):
        parser.error("仅 edit 需要 --label，仅 recover 需要 --backup")
    try:
        origin = read_receipt(args.receipt)
        need(
            not args.out.exists() and not args.out.is_symlink(),
            "请使用新的输出目录，原件不会被覆盖",
        )
        archive = load(args.archive, LIMIT)
        if args.action == "retexture":
            need(
                origin.get("archive_sha256") == digest(archive),
                "请使用与回执一致的原包，更换前先核对文件并修复缺件",
            )
        backup = load(args.backup, LIMIT) if args.backup else None
        with tempfile.TemporaryDirectory(dir=args.out.parent) as tmp:
            work = Path(tmp) / "result"
            work.mkdir(mode=0o700)
            if args.action == "verify-texture":
                from frametrace.blend_texture import verify_return

                data, check = verify_return(
                    work,
                    load(args.source, LIMIT),
                    read_receipt(args.source_receipt),
                    archive,
                    origin,
                    expected_texture=load(args.expected_texture, 6 * MIB)
                    if args.expected_texture
                    else None,
                )
            else:
                data, check = process(
                    work,
                    archive,
                    origin["manifest_sha256"],
                    backup=backup,
                    inspect=args.action == "reopen",
                    label=args.label,
                    texture=load(args.texture, 6 * MIB) if args.texture else None,
                    consent=args.consent,
                    texture_receipt=origin if args.texture else None,
                )
            # mkdir(exist_ok=False) also protects against a destination created during the run.
            args.out.mkdir(mode=0o700)
            try:
                for path in work.iterdir():
                    path.rename(args.out / path.name)
            except OSError:
                shutil.rmtree(args.out, ignore_errors=True)
                raise
        print(
            json.dumps(
                {
                    "status": data["state"],
                    "issues": check["issues"],
                    "restored": check["restored"],
                    "reopened": data["reopened"],
                    "independent_acceptance": False,
                },
                ensure_ascii=False,
            )
        )
        return 0 if check["ok"] else 2
    except (ValueError, OSError, RecursionError, KeyError, TypeError) as exc:
        print(
            str(exc)
            if type(exc) is ValueError
            else "文件或交接记录无法读取。请核对原件及输出目录。",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
