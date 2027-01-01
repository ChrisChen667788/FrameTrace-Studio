"""Prepare a read-only cut audit or splice independently rendered pickups into a new screening copy."""

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from frametrace.cg_cutcheck import native_tail
from frametrace.cg_proof import decode, measure, plan_for, prefix, verify_source
from frametrace.cg_render import (
    DRIVER,
    RESERVE,
    checked_volume,
    digest,
    guard,
    inspect_video,
    read,
    receipt,
    recipe,
    write,
)
from frametrace.fusion import CUTS, LENGTH, reuse_cycles_cache, sha, shutter_for


def inspect_cut(rows, results, end, *, opening=False):
    if not (
        len(rows) == len(results) >= 2
        and [r["frame"] for r in results]
        == [r["frame"] for r in rows]
        == list(range(end + 1 - len(rows), end + 1))
    ):
        raise ValueError("切点前需至少两个连续帧")
    if any(not abs(r["shutter"] - shutter_for(r["frame"])) < 1e-5 for r in rows):
        raise ValueError("切点快门不符")
    return {
        "frame": rows[0]["frame"] if opening else end,
        "luma": [r["luma"] for r in (results[:2] if opening else results[-2:])],
        "motion": results[1 if opening else -1]["motion"],
        "flags": sorted({f for r in results for f in r["flags"]}),
    }


def require_finished(queue, cfg, end):
    state = read(queue / "status.json")
    master = queue / "assembly.mp4"
    if not (
        end == LENGTH
        and state.get("job") == cfg["job"]
        and state.get("state") == "assembled"
        and state.get("requested") == state.get("verified") == LENGTH
        and not master.is_symlink()
        and master.is_file()
        and sha(master) == state["film"]["sha256"]
    ):
        raise ValueError("主任务未完成，或合成回执已变化")


def review(queue, project, dest, end, replacements, *, both_sides=False):
    cfg = plan_for(queue, project)
    if replacements:
        require_finished(queue, cfg, end)
    rows, clips = prefix(queue, cfg, end)
    plan = []
    chosen = []
    seen = set()
    for (a, b), (name, h) in zip(cfg["ranges"], clips):
        folder = queue
        group = rows[a - 1 : b]
        opening = both_sides and a in CUTS[1:]
        if b + 1 in CUTS or opening:
            if a == b:
                raise ValueError("此复核要求切点前同段至少两帧")
            before = inspect_cut(
                group,
                measure(decode(queue, [(name, h)], group, dest), group),
                b,
                opening=opening,
            )
            before["native"] = native_tail(folder / name, h, len(group), opening)
            patch = recipe(
                project / "work/湿磨装配-材质细化.blend",
                project,
                cfg["blend"],
                cfg["preset"],
                a,
                b,
                b - a + 1,
            )
            item = {
                "span": [a, b],
                "original": before,
                "original_sha256": h,
                "job": patch["job"],
                "driver": sha(DRIVER),
                "original_job": cfg["job"],
                "arguments": [
                    "--first",
                    str(a),
                    "--last",
                    str(b),
                    "--chunk",
                    str(b - a + 1),
                    "--profile",
                    cfg["preset"],
                    "--sha256",
                    cfg["blend"],
                ],
            }
            if both_sides:
                item["edge"] = "opening" if opening else "closing"
                item["cut"] = a - 1 if opening else b
            if b in replacements:
                folder = replacements[b]
                if (
                    folder.resolve() == queue.resolve()
                    or read(folder / "plan.json") != patch
                ):
                    raise ValueError("只接受同工程新任务")
                status = read(folder / "status.json")
                if (
                    status["job"] != patch["job"]
                    or status["state"] != "assembled"
                    or status["verified"] != len(group)
                ):
                    raise ValueError("补片尚未完成")
                rep = receipt(folder, patch, list(range(a, b + 1)))
                if not rep:
                    raise ValueError("补片无原始回执")
                old = group
                group = rep["source"]
                if any(
                    abs(x[k] - y[k]) > 1e-5
                    for x, y in zip(old, group, strict=True)
                    for k in ("focus_m", "exposure", "lens_mm", "fstop", "shutter")
                ):
                    raise ValueError("补片机位或曝光改变")
                if any(
                    abs(x["luma"] - y["luma"]) > 5
                    for x, y in zip(
                        old[1:] if opening else old[:-1],
                        group[1:] if opening else group[:-1],
                        strict=True,
                    )
                ):
                    raise ValueError("补片前导与原片亮度不一致")
                h = rep["clip"]["sha256"]
                pixels = set()
                for row in group:
                    verify_source(row, patch, pixels)
                if reuse_cycles_cache(range(a, b + 1)) or any(
                    r.get("persistent") is not False for r in group
                ):
                    raise ValueError("补片未隔离缓存")
                result = inspect_cut(
                    group,
                    measure(decode(folder, [(name, h)], group, dest), group),
                    b,
                    opening=opening,
                )
                result["native"] = native_tail(folder / name, h, len(group), opening)
                if result["flags"] or result["native"]["review"]:
                    raise ValueError("补片仍有画面警报")
                item.update(replacement=result, sha256=h)
                seen.add(b)
            plan.append(item)
        chosen.append((folder / name, h))
    if seen != set(replacements):
        raise ValueError("有非切点或超范围补片")
    return {
        "job": cfg["job"],
        "end": end,
        "cuts": plan,
        "remaining": [f - 1 for f in CUTS[1:] if f - 1 > end],
        "signed_off": False,
        "timeline": digest([(p.name, h) for p, h in chosen]),
    }, chosen


def assemble(chosen, dest, end, audio=None):
    # Copy video packets as-is. No resizing, interpolation or re-encoding.
    out = dest / "inspection-uhd.mp4"
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        folder = Path(tmp)
        files = []
        for p, h in chosen:
            if p.is_symlink() or sha(p) != h:
                raise ValueError("原片已变")
            (folder / p.name).symlink_to(p.resolve())
            files.append(f"file '{p.name}'\n")
        (folder / "input.txt").write_text("".join(files))
        args = [
            "nice",
            "-n",
            "15",
            "ffmpeg",
            "-n",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(folder / "input.txt"),
        ]
        if audio:
            args.extend(
                [
                    "-i",
                    str(audio),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a:0",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "224k",
                    "-af",
                    f"atrim=end={end / 24:.9f}",
                ]
            )
        movie = folder / "out.mp4"
        subprocess.run(
            [
                *args,
                "-c:v",
                "copy",
                "-video_track_timescale",
                "24000",
                "-movflags",
                "faststart",
                str(movie),
            ],
            check=True,
        )
        info = inspect_video(movie, 3840, end, "yuv444p10le")
        if any(sha(p) != h for p, h in chosen):
            raise ValueError("封装时片段变化")
        if audio:
            data = json.loads(
                subprocess.check_output(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-select_streams",
                        "a:0",
                        "-show_entries",
                        "stream=duration,channels,sample_rate",
                        "-of",
                        "json",
                        str(movie),
                    ]
                )
            )
            (st,) = data["streams"]
            if (
                st["channels"] != 2
                or st["sample_rate"] != "48000"
                or not abs(float(st["duration"]) - end / 24) < 0.025
            ):
                raise ValueError("音轨长度或采样不符")
            info["audio"] = st
        movie.rename(out)
    return info | {"sha256": sha(out)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("queue", "project", "dest"):
        p.add_argument(arg, type=Path)
    p.add_argument("--end", required=True, type=int)
    p.add_argument(
        "--replace", action="append", nargs=2, metavar=("END_FRAME", "JOB"), default=[]
    )
    p.add_argument("--preview", action="store_true")
    p.add_argument("--mix", type=Path)
    args = p.parse_args()
    volume = checked_volume()
    changes = {int(k): Path(v) for k, v in args.replace}
    if len(changes) != len(args.replace):
        p.error("重复替换")
    if volume and (
        any(
            volume / "render" not in x.resolve().parents
            for x in [args.queue, *changes.values()]
        )
        or any(
            volume / "projects" not in x.resolve().parents
            for x in [args.project, args.dest] + ([args.mix] if args.mix else [])
        )
    ):
        p.error("请使用指定工作盘")
    if args.mix and (
        not args.preview or args.mix.is_symlink() or args.mix.suffix.lower() != ".wav"
    ):
        p.error("仅在审片中接收本地 WAV")
    if changes and (
        args.end != LENGTH or read(args.queue / "status.json")["state"] != "assembled"
    ):
        p.error("当前全片未完成，不合入补片")
    dest = args.dest.resolve()
    guard(dest.parent, RESERVE + 2**30, dest.parent.stat().st_dev)
    dest.mkdir(mode=0o700)
    doc, chosen = review(args.queue, args.project, dest, args.end, changes)
    if args.preview:
        guard(
            dest,
            RESERVE + sum(p.stat().st_size for p, h in chosen) + 2**25,
            dest.stat().st_dev,
        )
        if args.mix:
            doc["mix"] = sha(args.mix)
        doc["movie"] = assemble(chosen, dest, args.end, args.mix)
        if args.mix and sha(args.mix) != doc["mix"]:
            raise ValueError("源混音变化")
    write(dest / "inspection.json", doc)
    print(json.dumps(doc, ensure_ascii=False))


if __name__ == "__main__":
    main()
