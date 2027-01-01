"""Prepare a portable shot review or validate notes against a new local decode."""

import argparse
import base64
import json
import os
import subprocess
from pathlib import Path

from frametrace import cg_timeline as tl
from frametrace.cg_board import catalog, production_catalog
from frametrace.cg_gate import check, load_strict
from frametrace.cg_proof import plan_for, prefix
from frametrace.cg_render import read
from frametrace.storage_profile import storage_root

UI = Path(__file__).resolve().parents[1] / "client/public/cg"


def snapshot(queue, project):
    cfg = plan_for(queue, project)
    status = read(queue / "status.json")
    check(status.get("signed_off") is False and status["verified"] > 0, "无可验分段")
    frames, clips = prefix(queue, cfg, status["verified"])
    check(len(frames) == status["verified"], "已读帧数与快照不符")
    return {
        "verified": len(frames),
        "total": status["requested"],
        "job": cfg["job"],
        "updated": status["updated"],
        "clips": len(clips),
        "inventory": tl.fingerprint(clips),
        "layers_verified": False,
        "signed_off": False,
    }


def save(dest, name, payload):
    with (dest / name).open("x", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, allow_nan=False)


def bundle(folder, timeline, movie, progress):
    payload = {
        "manifest": timeline,
        "progress": progress,
        "catalog": catalog() + production_catalog(),
    }
    if timeline["bytes"] <= 32 * 1024**2:
        payload["preview"] = base64.b64encode(movie.read_bytes()).decode()
    html = (
        (UI / "timeline.html")
        .read_text()
        .replace(
            '<link rel="stylesheet" href="cg.css">',
            "<style>" + (UI / "cg.css").read_text() + "</style>",
        )
    )
    html = html.replace(
        '<script src="timeline.js"></script>',
        "<script>window.ftReview="
        + json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c")
        + ";\n"
        + (UI / "timeline.js").read_text()
        + "</script>",
    )
    with (folder / "index.html").open("x", encoding="utf-8") as f:
        f.write(html)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "action", choices=["prepare", "request", "merge", "verify", "pixels"]
    )
    p.add_argument("movie", type=Path)
    p.add_argument("edit", type=Path, help="JSON with project, revision and shots")
    p.add_argument("output", type=Path)
    p.add_argument("--packet", type=Path, action="append", default=[])
    p.add_argument("--signature", type=Path, action="append", default=[])
    p.add_argument("--queue", type=Path)
    p.add_argument("--project-dir", type=Path)
    args = p.parse_args()
    try:
        root = storage_root()
        output = args.output.resolve()
        if root:
            check(output.is_relative_to(root / "projects"), "输出须在外盘项目区")
        check(not args.output.is_symlink() and not output.exists(), "需要新的输出目录")
        spec = load_strict(args.edit)
        timeline = tl.build(
            args.movie, spec["shots"], spec["project"], spec["revision"]
        )
        packets = [load_strict(path) for path in args.packet]
        check(args.action == "verify" or not args.signature, "仅验签模式接受签名")
        if args.action == "prepare":
            check(
                not packets and bool(args.queue) == bool(args.project_dir),
                "队列须与原始工程成对提供",
            )
            progress = snapshot(args.queue, args.project_dir) if args.queue else None
            output.mkdir(parents=True, exist_ok=False)
            save(output, "timeline.json", timeline)
            if progress:
                save(output, "progress.json", progress)
            bundle(output, timeline, args.movie, progress)
            print(
                json.dumps(
                    {
                        "frames": len(timeline["sources"]),
                        "uncertain": timeline["uncertain"],
                        "variable": timeline["variable"],
                        "progress": progress,
                        "signed_off": False,
                    }
                )
            )
            return 0
        if args.action == "pixels":
            check(len(packets) == 1, "需要一份逐帧回执")
            report = {
                "holds": tl.validate_pixels(timeline, packets[0]),
                "signed_off": False,
            }
        elif args.action == "request":
            check(len(packets) == 1, "每次仅为一位复核人导出")
            report = tl.request(timeline, packets[0])
        else:
            report = tl.consolidate(timeline, packets)
            if args.action == "verify":
                check(len(args.signature) == len(packets), "缺少签名")
                identities = []
                for packet, signature in zip(packets, args.signature, strict=True):
                    check(
                        all(
                            not Path(os.environ["FT_TRUST_FILE"])
                            .resolve()
                            .is_relative_to(f.resolve().parent)
                            for f in (args.movie, args.edit, signature, *args.packet)
                        ),
                        "名册应独立保管",
                    )
                    identities.append(
                        tl.verify_packet(
                            timeline, packet, load_strict(signature), output
                        )
                    )
                report["verified_reviewers"] = sorted(set(identities))
        output.mkdir(parents=True, exist_ok=False)
        save(output, args.action + ".json", report)
        return 0
    except (
        KeyError,
        ValueError,
        OSError,
        TypeError,
        ZeroDivisionError,
        subprocess.SubprocessError,
    ) as exc:
        p.error(
            str(exc)
            if isinstance(exc, ValueError)
            else "输入或运行环境不完整，未生成审核结论"
        )


if __name__ == "__main__":
    raise SystemExit(main())
