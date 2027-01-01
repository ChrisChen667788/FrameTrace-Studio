"""Review a pair of X204 meshes in translation without invoking CAD or a renderer."""

import argparse
import json
from pathlib import Path

from frametrace.cg_gate import load_strict
from frametrace.cg_render import checked_volume
from frametrace.fusion import sha
from frametrace.industrial_review.convex_sweep import sweep


def run(source, destination):
    data = load_strict(source)
    pin = sha(source)
    output = sweep(data)
    if sha(source) != pin:
        raise ValueError("源文件在复核期间被修改")
    output["source_file_sha256"] = pin
    with destination.open("x", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, allow_nan=False, indent=2)
    return output


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("destination", type=Path)
    args = cli.parse_args()
    if (
        args.destination.resolve() != args.destination
        or checked_volume() / "projects" not in args.destination.parents
    ):
        cli.error("请选择已核验外盘 projects 下的新 JSON 文件")
    result = run(args.source, args.destination)
    print(result["state"], result["hit_count"], len(result["unresolved"]))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
