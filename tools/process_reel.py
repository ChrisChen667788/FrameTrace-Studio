"""Prepare and review industrial process shots, then render only the approved take."""

import argparse
import itertools
import json
import shutil
import subprocess
from pathlib import Path

from frametrace.process_shot import BASE, KEYS, SHOTS, controls, photo_settings
from tools.direct_scene import save
from tools.render_assembly import run_local
from tools.render_scene import _read, digest

WORKER = Path(__file__).resolve().with_name("blender_process_shot.py")


def read(root, name):
    return json.loads(_read(root, name, 8 * 1024**2))


def take(
    root,
    source,
    shot,
    backend,
    params,
    *,
    draft=True,
    finish=None,
    width=1280,
    samples=8,
):
    binary = shutil.which("blender")
    if not binary or backend not in ("CPU", "METAL", "OPTIX", "CUDA", "HIP"):
        raise ValueError("请检查 Blender 和渲染设备")
    folder = source.resolve()
    original = folder / "scene.blend"
    data = read(folder, "assembly.json")
    check = read(folder, "check.json")
    s = data["settings"]
    if s["kind"] != SHOTS[shot] or s["reference"] or s.get("drive"):
        raise ValueError("需要同类整机新版工程")
    if (
        original.is_symlink()
        or digest(original) != data["blend_sha256"]
        or check["blend_sha256"] != data["blend_sha256"]
        or check["manifest_sha256"] != digest(folder / "assembly.json")
    ):
        raise ValueError("请先复核工程和清单")
    if width not in (1280, 1920) or type(samples) is not int or not 1 <= samples <= 128:
        raise ValueError("渲染规格不符")
    if finish is not None:
        from frametrace.process_shot import check_finish

        check_finish(finish)
        if SHOTS[shot] != "mill":
            raise ValueError("该照片参考仅用于磨机")
    root = root.absolute()
    settings = {
        "source": data["blend_sha256"],
        "shot": shot,
        "controls": controls(params),
        "backend": backend,
        "width": 640 if draft else width,
        "samples": 4 if draft else samples,
        "draft": draft,
        "finish": finish,
    }
    root.mkdir(mode=0o700)
    save(root / "task.json", settings)
    run_local(
        [
            binary,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            original,
            "--python-exit-code",
            "1",
            "-P",
            WORKER,
            "--",
            root,
        ],
        root,
        "build.log",
    )
    record = read(root, "scene.json")
    if (
        digest(original) != settings["source"]
        or record["scene"] != digest(root / "scene.blend")
        or record["task"] != digest(root / "task.json")
    ):
        raise ValueError("工程与输入不匹配")
    return record


def examine(root, source, *, profile=None, config=None, replay=None):
    from frametrace.process_review import choose, measured, propose

    initial = root / "initial"
    task = read(initial, "task.json")
    if (
        not task["draft"]
        or task["controls"] != BASE
        or task["source"] != digest(source / "scene.blend")
    ):
        raise ValueError("预览与输入不一致")
    baseline = measured(initial)
    plan = root / "review.json"
    if plan.exists():
        raise ValueError("已有复核记录，请使用新目录")
    # Reserve before any call so that a repeated CLI invocation cannot resubmit.
    save(
        root / "review-input.json",
        {"images": [digest(initial / f"{f:04d}.png") for f in KEYS], "stats": baseline},
    )
    result = propose(
        task["shot"], baseline, profile=profile, config=config, replay=replay
    )
    save(plan, result)
    applicant = result["proposal"]
    if applicant["decision"] == "revise":
        take(
            root / "revision",
            source,
            task["shot"],
            task["backend"],
            applicant["controls"],
            finish=task["finish"],
        )
        improved = measured(root / "revision")
    else:
        improved = baseline
    output = choose(baseline, improved)
    output["attempted"] = applicant["decision"] == "revise"
    output["samples"] = improved
    save(root / "selection.json", output)
    return output


def recover(root, source):
    """One bounded correction, only if a lower loss introduced a new problem."""
    from frametrace.process_review import choose, measured
    from frametrace.process_shot import mitigate

    selection = read(root, "selection.json")
    initial = read(root / "initial", "task.json")
    fallback = mitigate(selection, read(root, "review.json")["proposal"]["controls"])
    if fallback is None:
        return selection
    if initial["source"] != digest(source / "scene.blend"):
        raise ValueError("试片后更换了工程")
    take(
        root / "protected",
        source,
        initial["shot"],
        initial["backend"],
        fallback,
        finish=initial["finish"],
    )
    after = measured(root / "protected")
    output = choose(measured(root / "initial"), after)
    if output["selected"] == "revision":
        output["selected"] = "protected"
    output["samples"] = after
    save(root / "recovery.json", output)
    return output


def master(root, source, width=1280, samples=4):
    from frametrace.process_review import choose, measured

    selection = read(
        root, "recovery.json" if (root / "recovery.json").exists() else "selection.json"
    )
    pick = selection["selected"]
    if pick not in ("initial", "revision", "protected"):
        raise ValueError("未知的镜头决策")
    chosen = root / pick
    task = read(chosen, "task.json")
    if task["source"] != digest(source / "scene.blend") or not task["draft"]:
        raise ValueError("正式渲染需要相同工程")
    original = measured(root / "initial")
    if pick != "initial":
        comparison = choose(original, measured(chosen))
        if (
            comparison["selected"] != "revision"
            or comparison["after"] != selection["after"]
        ):
            raise ValueError("候选复核失败")
    record = take(
        root / "master",
        source,
        task["shot"],
        task["backend"],
        task["controls"],
        draft=False,
        finish=task["finish"],
        width=width,
        samples=samples,
    )
    if record["poses"] != read(chosen, "scene.json")["poses"]:
        raise ValueError("试片与母版机位变化")
    return pick


def reopen(folder):
    binary = shutil.which("blender")
    if not binary:
        raise ValueError("需要 Blender")
    if not (folder / "reopened.json").exists():
        run_local(
            [
                binary,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--python-exit-code",
                "1",
                "-P",
                WORKER.with_name("blender_process_check.py"),
                "--",
                folder.absolute(),
            ],
            folder,
            "reopen.log",
        )
    data = read(folder, "reopened.json")
    scene = read(folder, "scene.json")
    if (
        data["scene"] != digest(folder / "scene.blend")
        or scene["scene"] != data["scene"]
        or scene["task"] != digest(folder / "task.json")
        or data["frames"] != 96
    ):
        raise ValueError("复查记录与实际工程不符")
    return data


def finish_film(root):
    from frametrace.process_review import metrics, stats
    from tools.render_assembly import video
    from tools.verify_assembly import compare_encoded

    folder = root / "master"
    checked = reopen(folder)
    task = read(folder, "task.json")
    if task["width"] != 1280 or task["draft"]:
        raise ValueError("请选择 720p 工程母版")
    selected = read(
        root, "recovery.json" if (root / "recovery.json").exists() else "selection.json"
    )["selected"]
    if selected not in ("initial", "revision", "protected"):
        raise ValueError("选片不匹配")
    original = read(root / selected, "task.json")
    if (
        any(
            task[key] != original[key]
            for key in ("shot", "backend", "controls", "finish", "source")
        )
        or read(root / selected, "scene.json")["poses"]
        != read(folder, "scene.json")["poses"]
    ):
        raise ValueError("母版与试片的控制参数不一致")
    record = folder / "clip.json"
    if record.exists():
        output = read(folder, "clip.json")
    else:
        output = video(folder)
        save(record, output)
    errors = compare_encoded(folder, output)
    means = [row["mean"] for row in output["samples"]]
    changes = [round(y - x, 4) for x, y in itertools.pairwise(means)]
    peaks = [
        i + 2
        for i, (x, y) in enumerate(itertools.pairwise(changes))
        if x * y < 0 and min(abs(x), abs(y)) > 4.0
    ]
    result = {
        "selected": selected,
        "clip": digest(folder / "film.mp4"),
        "scene": checked["scene"],
        "timing": errors,
        "max_adjacent_luma": max(map(abs, changes)),
        "flash_candidates": peaks,
        "sample_metrics": metrics(
            [stats(folder / "frames" / f"{n:04d}.png") for n in KEYS]
        ),
    }
    if not (folder / "verified.json").exists():
        save(folder / "verified.json", result)
    elif read(folder, "verified.json") != result:
        raise ValueError("核对结果已变更")
    return result


def run(args):
    if args.render and not all(shutil.which(cmd) for cmd in ("ffmpeg", "ffprobe")):
        raise ValueError("出片须安装 FFmpeg 与 ffprobe")
    finish = None
    if args.finish is not None:
        if SHOTS[args.shot] != "mill":
            raise ValueError("只接受球磨机的照片参考")
        finish = photo_settings(read(args.finish.parent, args.finish.name))
    root = args.output
    root.mkdir(mode=0o700)
    take(root / "initial", args.source, args.shot, args.device, BASE, finish=finish)
    examine(
        root, args.source, profile=args.profile, config=args.config, replay=args.replay
    )
    result = recover(root, args.source)
    print("技术选片", result["selected"])
    if args.render:
        master(root, args.source, samples=args.samples)
        data = finish_film(root)
        print(
            "成片帧数",
            data["timing"]["frames"],
            "闪变候选",
            len(data["flash_candidates"]),
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, help="已有复开记录的整机渲染目录")
    p.add_argument("output", type=Path, help="尚不存在的输出目录")
    p.add_argument("--shot", choices=sorted(SHOTS), required=True)
    p.add_argument("--finish", type=Path)
    p.add_argument(
        "--device", choices=["METAL", "CPU", "CUDA", "OPTIX", "HIP"], default="CPU"
    )
    p.add_argument("--render", action="store_true")
    p.add_argument(
        "--samples", type=int, default=4, choices=range(1, 129), metavar="1..128"
    )
    group = p.add_mutually_exclusive_group()
    group.add_argument("--profile")
    group.add_argument("--config", type=Path)
    group.add_argument("--replay", type=Path)
    try:
        run(p.parse_args())
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        OSError,
        subprocess.SubprocessError,
    ) as error:
        p.exit(
            2,
            f"工艺镜头未完成 · {type(error).__name__}，请检查输入、任务和本地日志。\\n",
        )


if __name__ == "__main__":
    main()
