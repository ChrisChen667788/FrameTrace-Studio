"""Optional art direction. Only the generic brief is sent, never the source assembly."""

import argparse
import hashlib
import json
from pathlib import Path

from frametrace.assembly_direction import TITLES, parse, prompt, standard
from tools.direct_scene import save


def prepare(
    output, kind, *, profile=None, config=None, replay=None, live=False, fixed=False
):
    if (
        kind not in TITLES
        or int(live) != int(profile is not None) + int(config is not None)
        or int(fixed) + int(live) + int(replay is not None) > 1
    ):
        raise ValueError("请选择一种有效模式和一种装配")
    text = prompt(kind)
    output.mkdir(mode=0o700)
    (output / "prompt.txt").write_text(text, encoding="utf-8")
    status = {
        "schema": "frametrace.assembly.v1",
        "kind": kind,
        "mode": "live"
        if live
        else "replay"
        if replay
        else "fixed"
        if fixed
        else "preview",
        "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "validated": False,
    }
    try:
        if live:
            from frametrace.scene_provider import generate

            info, raw = generate(text, profile=profile, config=config, max_tokens=2300)
            status["provider"] = info
            plan = parse(raw)
        elif fixed:
            plan = parse(json.dumps(standard(kind)))
        elif replay:
            if (
                replay.is_symlink()
                or not replay.is_file()
                or replay.stat().st_size > 16384
            ):
                raise ValueError("请指定本地导演稿")
            plan = parse(replay.read_text(encoding="utf-8"))
        else:
            return status
        path = output / "direction.json"
        save(path, plan)
        status.update(
            validated=True,
            direction_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        return status
    finally:
        save(output / "run.json", status)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--kind", choices=sorted(TITLES), required=True)
    method = p.add_mutually_exclusive_group()
    method.add_argument("--live", action="store_true")
    method.add_argument("--fixed", action="store_true")
    method.add_argument("--replay", type=Path)
    route = p.add_mutually_exclusive_group()
    route.add_argument("--profile")
    route.add_argument("--config", type=Path)
    try:
        print(json.dumps(prepare(**vars(p.parse_args())), ensure_ascii=False))
    except (ValueError, OSError) as exc:
        p.exit(2, f"装配导演稿未完成 · {exc}\n")


if __name__ == "__main__":
    main()
