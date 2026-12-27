"""Registry control plane, deliberately unavailable to the browser."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import Registry
from .guard import MAX_BODY, need, read_json


def main():
    cli = argparse.ArgumentParser(description="镜证本地制作管线目录，默认只读，不派单")
    cli.add_argument("--root", type=Path, required=True, help="镜证本机工作区")
    cli.add_argument("--revision", type=int, help="目录修订号，写入时必填")
    cli.add_argument("--install", type=Path, help="经管理员复核的端点 JSON 数组")
    cli.add_argument("--restore", type=int, help="回退至先前版本，同时关闭远程美术许可")
    cli.add_argument(
        "--art-external", choices=["on", "off"], help="图像任务外发总开关，仍须逐单确认"
    )
    cli.add_argument("--project", help="只读预览某工程配置")
    args = cli.parse_args()
    try:
        registry = Registry(args.root)
        if args.install is not None or args.art_external or args.restore is not None:
            need(args.project is None, "项目查看与目录管理分开执行")
            entries = []
            if args.install:
                with args.install.open("rb") as source:
                    entries = read_json(source.read(MAX_BODY + 1))
            result = registry.install(
                entries,
                revision=args.revision,
                restore=args.restore,
                art_external=args.art_external == "on" if args.art_external else None,
            )
        else:
            result = registry.view(args.project) if args.project else registry.catalog()
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        cli.error("无法读取配置文件" if isinstance(exc, OSError) else str(exc))


if __name__ == "__main__":
    main()
