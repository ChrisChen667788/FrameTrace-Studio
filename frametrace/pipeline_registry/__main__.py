"""Registry control plane, deliberately unavailable to the browser."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import Registry
from .guard import MAX_BODY, need, read_json


def main():
    cli = argparse.ArgumentParser(
        description="镜证本地制作管线目录，默认只读，不派单。配乐提供方 ACE Music https://acemusic.ai"
    )
    cli.add_argument("--root", type=Path, required=True, help="镜证本机工作区")
    cli.add_argument("--revision", type=int, help="目录修订号，写入时必填")
    cli.add_argument("--install", type=Path, help="经管理员复核的端点 JSON 数组")
    cli.add_argument("--restore", type=int, help="回退至先前版本，同时关闭远程美术许可")
    cli.add_argument(
        "--art-external", choices=["on", "off"], help="图像任务外发总开关，仍须逐单确认"
    )
    cli.add_argument(
        "--check", action="store_true", help="仅预检安装或恢复差异，不写入修订"
    )
    cli.add_argument("--expect-digest", help="写入时绑定预检返回的目录摘要")
    cli.add_argument("--project", help="只读预览工程，或限定手动探测的范围")
    cli.add_argument(
        "--probe",
        nargs=2,
        metavar=("STAGE", "ENDPOINT"),
        help="仅探测当前工程选定的执行端",
    )
    cli.add_argument("--fingerprint", help="从 --project 预先核对的工程指纹")
    cli.add_argument(
        "--approve-probe",
        action="store_true",
        help="同意本次本机版本检查或回环、内网 HEAD",
    )

    args = cli.parse_args()
    try:
        registry = Registry(args.root)
        manage = (
            args.install is not None or args.art_external or args.restore is not None
        )
        need(
            manage or not (args.check or args.expect_digest is not None),
            "请选择安装、恢复或许可变更",
        )
        need(
            args.probe or not (args.approve_probe or args.fingerprint is not None),
            "请指定探测的工序和执行端",
        )
        if manage:
            need(args.project is None and not args.probe, "项目操作与目录管理分开执行")
            need(args.restore is None or args.install is None, "安装与恢复须分开执行")
            entries = []
            if args.install:
                with args.install.open("rb") as source:
                    entries = read_json(source.read(MAX_BODY + 1))
            result = registry.install(
                entries,
                revision=args.revision,
                restore=args.restore,
                art_external=args.art_external == "on" if args.art_external else None,
                check_only=args.check,
                expected_digest=args.expect_digest,
            )
        elif args.probe:
            need(
                args.project and args.fingerprint and args.revision is None,
                "请提供工程编号和已核对的工程指纹",
            )
            result = registry.probe(
                args.project,
                *args.probe,
                fingerprint=args.fingerprint,
                approved=args.approve_probe,
            )
        else:
            result = registry.view(args.project) if args.project else registry.catalog()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        cli.error("无法读取配置文件" if isinstance(exc, OSError) else str(exc))


if __name__ == "__main__":
    main()
