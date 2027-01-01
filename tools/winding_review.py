"""Run the X204 indexed-shell audit offline with the same evidence as the workshop."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from frametrace.cg_render import checked_volume
from frametrace.studio_ops import x204


def inspect(source, target, limit=0.5):
    if (
        source.is_symlink()
        or not source.is_file()
        or not 0 < source.stat().st_size <= 4 * 1024**2
    ):
        raise ValueError("请指定 4 MiB 内的本地原件")
    raw = source.read_bytes()
    target.mkdir(mode=0o700)
    result = x204.run(
        SimpleNamespace(out=target),
        {"source": x204.WINDING, "indexed": raw, "wall": limit},
    )
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("target", type=Path)
    cli.add_argument("--wall", type=float, default=0.5, help="抽查阈值（毫米）")
    args = cli.parse_args()
    projects = checked_volume() / "projects"
    if args.target.resolve() != args.target or projects not in args.target.parents:
        cli.error("请指定已核验外盘项目下的新输出目录")
    result = inspect(args.source, args.target, args.wall)
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result["data"]["state"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
