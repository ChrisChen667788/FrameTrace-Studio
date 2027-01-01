"""Report local playback and stem diagnostics. No GPU or production writes."""

import argparse
from pathlib import Path

from frametrace.cg_playback import mix_check, preview, proxies, replay
from frametrace.media_next.local import read_json, save, stage
from frametrace.storage_profile import storage_root


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    seek = sub.add_parser("seek")
    seek.add_argument("--proxy", action="store_true")
    seek.add_argument("paths", nargs=2, type=Path)
    seek.add_argument("--attempts", type=int, default=20)
    mix = sub.add_parser("mix")
    mix.add_argument("folder", type=Path)
    mix.add_argument("policy", type=Path)
    mix.add_argument("--preview-duck-db", type=float)
    for parser in [seek, mix]:
        parser.add_argument("output", type=Path)
    args = p.parse_args()
    base = storage_root()
    if base and base / "projects" not in args.output.resolve().parents:
        p.error("请使用项目盘的新目录")
    with stage(args.output) as target:
        if args.mode == "seek":
            result = (
                proxies(args.paths, target, args.attempts)
                if args.proxy
                else replay(args.paths, args.attempts)
            )
            result["limits_ms"] = {"alternating": 350, "pair": 500}
            result["issues"] = [
                k
                for k, ms in result["limits_ms"].items()
                if result["results"][k]["p95_ms"] > ms
            ]
            if any(v["max_edge_drift_frames"] > 1 for v in result["sources"]):
                result["issues"].append("packet_sync")
        elif args.preview_duck_db is not None:
            result = preview(
                args.folder, read_json(args.policy), target, args.preview_duck_db
            )
        else:
            result = mix_check(args.folder, read_json(args.policy))
        save(target / "report.json", result)
    print("待复核", *result["issues"])
    return 2 if result["issues"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
