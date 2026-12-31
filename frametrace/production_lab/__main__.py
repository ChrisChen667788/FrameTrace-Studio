"""Run or check a new local production folder without reading a workspace or cloud keys."""

import argparse
import json
import re
import sys
from pathlib import Path

from .core import (
    DATA_LIMIT,
    FILE_LIMIT,
    INPUT_LIMIT,
    MIB,
    encode,
    execute,
    feature,
    parse,
    registry,
    revision,
    sha,
)


def _read(path, limit):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
        raise ValueError("需要限额内的常规本机文件")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError("文件超限")
    return data


def package(item, inputs, folder):
    report, files = execute(item, inputs)
    payloads = {
        "input.json": encode(inputs, INPUT_LIMIT),
        "result.json": encode(report, DATA_LIMIT + 256),
        **files,
    }
    manifest = {
        "format": "frametrace.lab.1",
        "step": item.step,
        "catalog": revision(),
        "independent_acceptance": False,
        "files": {
            name: {"sha256": sha(raw), "size": len(raw)}
            for name, raw in payloads.items()
        },
    }
    raw = encode(manifest)
    folder.mkdir(mode=0o700, parents=False, exist_ok=False)
    created = []
    try:
        for name, content in [*payloads.items(), ("manifest.json", raw)]:
            with (folder / name).open("xb") as stream:
                created.append(name)
                stream.write(content)
    except OSError:
        # Never replace or clean an existing folder.
        for name in created:
            (folder / name).unlink(missing_ok=True)
        folder.rmdir()
        raise
    return {
        "step": item.step,
        "manifest_sha256": sha(raw),
        "artifacts": len(files),
        "summary": report["summary"],
        "warnings": report["warnings"],
        "independent_acceptance": False,
    }


def verify(folder, pin):
    if (
        folder.is_symlink()
        or not folder.is_dir()
        or not re.fullmatch("[a-f0-9]{64}", pin)
    ):
        raise ValueError("需要原始目录和另外保存的清单摘要")
    raw = _read(folder / "manifest.json", MIB)
    if sha(raw) != pin:
        raise ValueError("清单与原始摘要不符")
    body = parse(raw)
    mapping = body["files"]
    if (
        body.get("format") != "frametrace.lab.1"
        or body.get("independent_acceptance") is not False
        or not isinstance(mapping, dict)
        or not 2 <= len(mapping) <= 102
        or not {"input.json", "result.json"} <= mapping.keys()
        or "manifest.json" in mapping
    ):
        raise ValueError("清单结构不符")
    if {f.name for f in folder.iterdir()} != set(mapping) | {"manifest.json"}:
        raise ValueError("新增文件或缺件，请找回原始目录")
    remaining = FILE_LIMIT
    checked = None
    for name, meta in mapping.items():
        if name == "input.json":
            content = _read(folder / name, INPUT_LIMIT)
        elif name == "result.json":
            content = checked = _read(folder / name, DATA_LIMIT + 256)
        else:
            content = _read(folder / name, remaining)
            remaining -= len(content)
        if meta != {"sha256": sha(content), "size": len(content)}:
            raise ValueError("文件与原始清单不符")
    result = parse(checked, DATA_LIMIT + 256)
    result_hash = result.pop("result_sha256")
    attached = {
        f["name"]: {"size": f["size"], "sha256": f["sha256"]} for f in result["files"]
    }
    if (
        result.get("step") != body["step"]
        or body["catalog"] != result["catalog"]
        or result.get("independent_acceptance") is not False
        or result.get("published") is not False
        or result.get("input_sha256") != mapping["input.json"]["sha256"]
        or result_hash != sha(encode(result))
        or len(attached) != len(result["files"])
        or attached
        != {k: v for k, v in mapping.items() if k not in {"input.json", "result.json"}}
    ):
        raise ValueError("输入、产物与运行报告不匹配")
    return {
        "step": body["step"],
        "files_verified": len(mapping),
        "catalog_matches": body["catalog"] == revision(),
        "independent_acceptance": False,
        "scope": "仅校验本地文件与外部保存的摘要",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    sub.add_parser("sample").add_argument("step", type=int)
    task = sub.add_parser("run")
    task.add_argument("step", type=int)
    task.add_argument("--input", required=True, type=Path)
    task.add_argument("--out", required=True, type=Path)
    check = sub.add_parser("verify")
    check.add_argument("folder", type=Path)
    check.add_argument("--pin", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "list":
            value = [
                {"step": f.step, "target": f.target, "title": f.title, "goal": f.goal}
                for f in registry().values()
            ]
        elif args.command == "sample":
            value = feature(args.step).example
        elif args.command == "run":
            value = package(
                feature(args.step), parse(_read(args.input, INPUT_LIMIT)), args.out
            )
        else:
            value = verify(args.folder, args.pin)
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        RuntimeError,
    ) as exc:
        msg = (
            str(exc)
            if type(exc) is ValueError
            else "检查文件格式、输入参数，输出目录需为新目录"
        )
        print(msg, file=sys.stderr)
        return 2
    print(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
