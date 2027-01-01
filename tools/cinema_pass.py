"""Local cinematic production. Never run generated code or replace an existing edit."""

import argparse
import json
import shutil
import subprocess
from pathlib import Path

from frametrace.cinema_qc import check
from frametrace.cinema_vision import BASE, SUBJECTS, controls, review, validate_route
from frametrace.grind_dynamics import simulate
from frametrace.grind_fluid import solve
from frametrace.storage_profile import output_path
from tools.direct_scene import save
from tools.render_assembly import run_local, validate_image
from tools.render_scene import _read, digest

BUILDER = Path(__file__).resolve().with_name("blender_cinema.py")
CHECK = BUILDER.with_name("blender_cinema_check.py")
FRAMES = {"drum": 48, "wet": 72, "rotor": 48}
LOOK = {
    "drum": {"distance": 1.05},
    "wet": {"roughness": -0.02, "focus": 0.99},
    "rotor": {"roughness": 0.022, "focus": 0.985},
}
DEVICES = ("CPU", "METAL", "CUDA", "OPTIX", "HIP")


def source_scene(shot, folder):
    if shot == "wet":
        if folder is not None:
            raise ValueError("湿磨计算截面无需外部工程")
        return None, None
    if not folder:
        raise ValueError("请指定上一步复开通过的工艺目录")
    original = folder / "scene.blend"
    if original.is_symlink() or not original.is_file():
        raise ValueError("缺少工艺工程")
    proof = json.loads(_read(folder, "reopened.json"))
    scene = json.loads(_read(folder, "scene.json", 1024**2))
    task = json.loads(_read(folder, "task.json"))
    key = {"drum": "mill", "rotor": "turbine"}[shot]
    sha = digest(original)
    if not (
        task["shot"] == proof["shot"] == key
        and not task["draft"]
        and proof["scene"] == scene["scene"] == sha
        and scene["task"] == digest(folder / "task.json")
        and proof["external_paths"] == 0
        and proof["frames"] == 96
    ):
        raise ValueError("请提供同类已复开的可信工艺工程")
    return original.resolve(), sha


def make_cache(count):
    particles = simulate(frames=count, min_hz=864)
    fluid = solve(particles, cells=192, level=-0.57)
    if (
        particles["stats"]["mass_error_kg"] > 1e-8
        or fluid["stats"]["max_relative_mass_error"] > 1e-8
        or fluid["stats"]["max_courant"] > 1
    ):
        raise ValueError("计算未通过守恒或时间步检查")
    return {"particles": particles, "fluid": fluid}


def plan(shot, mode, backend, width=None, samples=None, params=None):
    n = FRAMES[shot]
    defaults = {
        "preview": (832, 8, [1, n // 2, n]),
        "still": (3840, 32, [n // 2]),
        "movie": (1920, 10, list(range(1, n + 1))),
    }
    w, s, selected = defaults[mode]
    w = w if width is None else width
    s = s if samples is None else samples
    if (
        backend not in DEVICES
        or type(w) is not int
        or w not in (640, 768, 832, 1280, 1920, 3840)
        or type(s) is not int
        or not 1 <= s <= 128
    ):
        raise ValueError("不支持的渲染配置")
    return {
        "shot": shot,
        "backend": backend,
        "width": w,
        "samples": s,
        "frames": n,
        "selected": selected,
        "controls": controls(BASE | LOOK[shot] if params is None else params),
    }


def encode(paths, movie, cuts=()):
    if not paths or movie.exists():
        raise ValueError("需要帧序列和新的输出路径")
    # Use stdin, never an ffmpeg concat file constructed from user paths.
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-n",
        "-f",
        "image2pipe",
        "-framerate",
        "24",
        "-vcodec",
        "png",
        "-i",
        "pipe:0",
        "-an",
        "-vf",
        "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1",
        "-c:v",
        "libx264",
        "-preset",
        "medium",
        "-crf",
        "14",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-movie_timescale",
        "24000",
        "-video_track_timescale",
        "24000",
        "-movflags",
        "+faststart",
        str(movie.resolve()),
    ]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE) as proc:
        for frame in paths:
            with frame.open("rb") as stream:
                shutil.copyfileobj(stream, proc.stdin)
        proc.stdin.close()
        if proc.wait(timeout=600):
            raise ValueError("编码失败")
    return check(paths, movie, cuts=cuts)


def render(target, task, source, checksum, cache):
    binary = shutil.which("blender")
    if not binary:
        raise ValueError("缺少 Blender")
    target.mkdir(mode=0o700)
    (target / "frames").mkdir()
    if cache is not None:
        save(target / "cache.json", cache)
    save(target / "task.json", task)
    common = [binary, "-b", "--factory-startup", "--disable-autoexec"]

    def run(project, script, log, *more):
        args = common + ([project] if project else [])
        run_local(
            args + ["--python-exit-code", "1", "-P", script, "--", target, *more],
            target,
            log,
        )

    if source and digest(source) != checksum:
        raise ValueError("渲染前来源工程已变化")
    run(source, BUILDER, "build.log")
    if source and digest(source) != checksum:
        raise ValueError("来源工程已变化")
    project = target / "scene.blend"
    run(project, CHECK, "check.log")
    record = json.loads(_read(target, "cinema-check.json"))

    def validate():
        if (
            digest(project) != record["scene"]
            or digest(target / "task.json") != record["task"]
            or (cache is not None and digest(target / "cache.json") != record["cache"])
        ):
            raise ValueError("工程、渲染清单或解算缓存发生变化")

    validate()
    run(project, BUILDER, "render.log", "reopen")
    validate()
    paths = [target / "frames" / f"{i:04d}.png" for i in task["selected"]]
    stats = [validate_image(frame, task["width"])[1] for frame in paths]
    save(
        target / "manifest.json",
        {"source": checksum, "scene": record["scene"], "frames": stats},
    )
    if task["selected"] == list(range(1, task["frames"] + 1)):
        save(target / "qc.json", encode(paths, target / "film.mp4"))
    return paths


def offset(params, proposal):
    """Vision produces an adjustment relative to neutral, not the whole art direction."""
    from frametrace.cinema_vision import LIMITS

    if proposal is None or proposal["decision"] != "revise":
        return None
    patch = controls(proposal["controls"])
    adjusted = {}
    for k, (lo, hi) in LIMITS.items():
        adjusted[k] = round(min(hi, max(lo, params[k] + patch[k] - BASE[k])), 6)
    return controls(adjusted) if adjusted != params else None


def produce(
    folder, task, *, source=None, ollama=None, replay=None, retry=False, port=11434
):
    shot = task["shot"]
    validate_route(ollama, replay)
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("请指定有效本地端口")
    original, checksum = source_scene(shot, source)
    n = task["frames"]
    if retry and (not ollama or replay or len(task["selected"]) > 3):
        raise ValueError("自动再导演只适用于明确指定本机模型的试片或单帧")
    folder.mkdir(mode=0o700)
    folder = folder.resolve()
    cache = make_cache(n) if shot == "wet" else None

    def attempt(label, spec, repeat=None):
        dest = folder / label
        frames = render(dest, spec, original, checksum, cache)
        indices = spec["selected"]
        keys = (
            [frames[indices.index(i)] for i in (1, n // 2, n)]
            if len(indices) > 3
            else frames
        )
        analysis = review(shot, keys, ollama=ollama, replay=repeat, port=port)
        save(dest / "vision.json", analysis)
        guard = json.loads(_read(dest, "cinema-check.json")).get("rotor", {})
        if guard.get("inspect"):
            return {
                "decision": "inspect",
                "controls": dict(BASE),
                "inspect": guard["inspect"],
            }
        return analysis["proposal"]

    first = attempt("original", task, replay)
    patch = offset(task["controls"], first) if retry else None
    report = {
        "shot": shot,
        "first": first,
        "revision": None,
        "selected": "original",
        "human_review": True,
    }
    if patch:
        report["revision"] = attempt("revision", task | {"controls": patch})
        # No automatic aesthetic approval, no recursion, always preserve the original.
    save(folder / "selection.json", report)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(
        description="本机工业精修。默认只渲染三个时点，不自动请求模型。"
    )
    p.add_argument("output", type=Path, nargs="?", help="新目录，已配置外盘时可省略")
    p.add_argument("--shot", required=True, choices=SUBJECTS)
    p.add_argument(
        "--source", type=Path, help="可信上轮工艺 master 目录，仅整机与转子使用"
    )
    p.add_argument("--mode", choices=["preview", "movie", "still"], default="preview")
    p.add_argument("--device", choices=DEVICES, default="CPU")
    p.add_argument("--width", type=int)
    p.add_argument("--samples", type=int)
    p.add_argument("--port", type=int, default=11434, help="本机 Ollama 端口")
    group = p.add_mutually_exclusive_group()
    group.add_argument("--ollama", help="只用本机已安装的视觉模型")
    group.add_argument("--replay", type=Path)
    p.add_argument(
        "--retry", action="store_true", help="符合审片条件时允许追加一次方案，保留原稿"
    )
    args = p.parse_args(argv)
    destination = output_path(p, args.output, "render", args.shot)
    try:
        task = plan(args.shot, args.mode, args.device, args.width, args.samples)
        result = produce(
            destination,
            task,
            source=args.source,
            ollama=args.ollama,
            replay=args.replay,
            retry=args.retry,
            port=args.port,
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        p.error(f"执行中止，检查来源、输出目录与本地日志。{type(exc).__name__}")
    if args.output is None:
        result["output"] = str(destination)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
