"""One job, no polling. Wait for the existing producer lease; never edit the producer."""

import argparse
import fcntl
import os
import time
import wave
from pathlib import Path

from frametrace.cg_proof import audit, measure, plan_for, prefix
from frametrace.cg_render import (
    DRIVER,
    RESERVE,
    call,
    checked_volume,
    digest,
    exclusive,
    guard,
    read,
    receipt,
    recipe,
    run,
    write,
)
from frametrace.fusion import CUTS, LENGTH, sha
from tools.cg_conform import check_sound
from tools.cg_pickups import assemble, require_finished, review


def wait_writer(queue):
    """OS wakes this task on close, including on a producer crash. Completion is checked separately."""
    lock = queue / "run.lock"
    if lock.is_symlink() or not lock.is_file():
        raise ValueError("未找到本次任务的进程锁")
    with lock.open("rb") as f:
        fcntl.flock(f, fcntl.LOCK_SH)
        if not os.path.samestat(os.fstat(f.fileno()), lock.stat()):
            raise ValueError("渲染锁被更换")


def needs_pickup(item):
    src = item["original"]
    return bool(src["flags"] or src["native"]["review"])


def targets(doc):
    expected = [
        (n - 1, edge, [n - 3, n - 1] if edge == "closing" else [n, n + 2])
        for n in CUTS[1:]
        for edge in ("closing", "opening")
    ]
    if (
        doc["end"] != LENGTH
        or [(i["cut"], i["edge"], i["span"]) for i in doc["cuts"]] != expected
    ):
        raise ValueError("切点复验不完整")
    return [i for i in doc["cuts"] if needs_pickup(i)]


def pin(queue, project, mix, blender, job):
    cfg = plan_for(queue, project)
    if cfg["job"] != job or cfg["ranges"] != [
        [n, n + 2] for n in range(1, LENGTH + 1, 3)
    ]:
        raise ValueError("只跟随指定的三帧分段作业")
    with wave.open(str(mix), "rb") as f:
        if (f.getnchannels(), f.getframerate(), f.getnframes()) != (
            2,
            48000,
            60 * 48000,
        ):
            raise ValueError("需要 60 秒双声道混音")
    files = [
        DRIVER,
        DRIVER.with_name("blender_process_shot.py"),
        DRIVER.parents[1] / "frametrace/fusion.py",
        DRIVER.parents[1] / "frametrace/mill_3d.py",
        blender,
    ]
    return {
        "job": job,
        "mix": sha(mix),
        "driver": sha(DRIVER),
        "runtime": digest([sha(p) for p in files]),
    }


def decode_conform(path, records):
    raw = call(
        [
            "nice",
            "-n",
            "15",
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-threads",
            "2",
            "-filter_threads",
            "1",
            "-i",
            str(path),
            "-an",
            "-fps_mode",
            "passthrough",
            "-vf",
            "scale=224:126:flags=area,format=gray",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    return measure(raw, records)


def process(queue, project, mix, blender, out, job, wait):
    base = checked_volume()
    if (
        not base
        or queue.parent != base / "render"
        or any(base / "projects" not in p.parents for p in [project, mix, out])
        or any(p.resolve(strict=True) != p for p in [queue, project, mix, out.parent])
        or out.is_symlink()
    ):
        raise ValueError("跟随任务仅支持当前工作盘内独立目录")
    device = base.stat().st_dev
    guard(out.parent, RESERVE + 2**30, device)
    identity = pin(queue, project, mix, blender, job)
    state = read(queue / "status.json")
    if (
        state["job"] != job
        or state["requested"] != LENGTH
        or state["state"] not in ("rendering", "verified", "assembled")
    ):
        raise ValueError("主队列未在执行或已中断")
    out.mkdir(mode=0o700)
    status = out / "state.json"

    def set_state(name, **details):
        guard(out, 0, device)
        write(
            status,
            dict(
                identity=identity,
                state=name,
                pid=os.getpid(),
                updated=time.time(),
                signed_off=False,
                **details,
            ),
        )

    def safe():
        if checked_volume() != base:
            raise OSError("工作盘已变")
        guard(out, RESERVE + 2**30, device)
        if (out / "PAUSE").exists() or (queue / "PAUSE").exists():
            raise InterruptedError("已按要求停止后续操作")
        if pin(queue, project, mix, blender, job) != identity:
            raise ValueError("输入、混音或补渲环境已改变")

    lease = base / "render" / ("follow-" + job)
    if lease.resolve() != lease:
        raise ValueError("跟随锁路径异常")
    lease.mkdir(mode=0o700, exist_ok=True)
    with exclusive(lease), exclusive(out):
        try:
            if wait and state["state"] != "assembled":
                set_state("waiting_for_producer", verified_at_start=state["verified"])
                wait_writer(queue)
            safe()
            cfg = plan_for(queue, project)
            require_finished(queue, cfg, LENGTH)
            set_state("checking_original")
            original = audit(queue, project, out / "original", LENGTH)
            before, _ = review(queue, project, out, LENGTH, {}, both_sides=True)
            write(out / "cuts-before.json", before)
            todo = targets(before)
            replacements = {}
            scene = project / "work/湿磨装配-材质细化.blend"
            for i in todo:
                safe()
                a, b = i["span"]
                patch = recipe(scene, project, cfg["blend"], cfg["preset"], a, b, 3)
                if patch["job"] != i["job"] or patch["driver"] != identity["driver"]:
                    raise ValueError("补片参数变化")
                folder = base / "render" / ("pickup-" + patch["job"])
                if folder.is_symlink() or folder.resolve() != folder:
                    raise ValueError("补片目录异常")
                set_state("pickup", span=[a, b], pickup=patch["job"])
                run(folder, scene, blender, patch)
                if read(folder / "status.json")["state"] != "assembled":
                    raise InterruptedError("补片未完成，检查电源及暂停标记")
                replacements[b] = folder
            safe()
            set_state("checking_pickups")
            after, chosen = review(
                queue, project, out, LENGTH, replacements, both_sides=True
            )
            write(out / "cuts-after.json", after)
            if [(x["job"], x["original_sha256"]) for x in targets(after)] != [
                (x["job"], x["original_sha256"]) for x in todo
            ] or any("replacement" not in x for x in targets(after)):
                raise ValueError("补片清单变化")
            rows, clips = prefix(queue, cfg, LENGTH)
            if original["clip_list_sha256"] != digest(clips):
                raise ValueError("复验期间原片变化")
            for b, folder in replacements.items():
                patch = read(folder / "plan.json")
                rep = receipt(folder, patch, list(range(b - 2, b + 1)))
                if rep["clip"]["sha256"] != chosen[b // 3 - 1][1]:
                    raise ValueError("补片回执变化")
                rows[b - 3 : b] = rep["source"]
            safe()
            guard(
                out, RESERVE + sum(p.stat().st_size for p, _ in chosen) + 2**28, device
            )
            set_state("conforming")
            film = assemble(chosen, out, LENGTH, mix)
            movie = out / "inspection-uhd.mp4"
            sound = check_sound(movie)
            frames = decode_conform(movie, rows)
            safe()
            if sha(movie) != film["sha256"] or len(frames) != LENGTH:
                raise ValueError("复验期间影片改变")
            alerts = [r["frame"] for r in frames if r["flags"]]
            write(
                out / "proof.json",
                {
                    "original": before["timeline"],
                    "timeline": after["timeline"],
                    "frames": frames,
                    "alerts": alerts,
                    "sound": sound,
                    "film": film,
                    "signed_off": False,
                },
            )
            set_state(
                "manual_review" if alerts else "screening_only",
                film=film["sha256"],
                alerts=alerts,
                patched_ends=sorted(replacements),
            )
        except Exception as exc:
            if out.is_dir() and out.stat().st_dev == device:
                set_state("stopped", reason=type(exc).__name__, message=str(exc)[:200])
            raise


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("queue", "project", "mix", "blender", "out"):
        p.add_argument(k, type=Path)
    p.add_argument("--job", required=True)
    p.add_argument("--wait", action="store_true")
    process(**vars(p.parse_args()))


if __name__ == "__main__":
    main()
