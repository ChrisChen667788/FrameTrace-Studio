"""Local-only rendering of a compatible trusted source with a bounded direction."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from frametrace.assembly_direction import FPS, TITLES, N, parse, prompt
from tools.assemble_routed_film import probe
from tools.direct_scene import save
from tools.render_scene import _read, digest
from tools.verify_assembly import verify

WORKER = Path(__file__).with_name("blender_assembly_worker.py").resolve()
CHECK = WORKER.with_name("blender_assembly_check.py")


def checked(folder):
    rec = json.loads(_read(folder, "run.json"))
    if (
        not isinstance(rec, dict)
        or rec.get("schema") != "frametrace.assembly.v1"
        or rec.get("validated") is not True
        or rec.get("kind") not in TITLES
    ):
        raise ValueError("需要已通过校验的装配导演稿")
    text = _read(folder, "prompt.txt")
    raw = _read(folder, "direction.json", 16384)
    if text != prompt(rec["kind"]).encode() or any(
        hashlib.sha256(b).hexdigest() != rec.get(k + "_sha256")
        for b, k in [(text, "prompt"), (raw, "direction")]
    ):
        raise ValueError("题目或导演稿发生了变化")
    parse(raw.decode("utf-8"))
    return rec["kind"], raw


def run_local(args, root, log):
    keys = {
        "HOME",
        "PATH",
        "TMPDIR",
        "USER",
        "LANG",
        "LC_ALL",
        "DISPLAY",
        "SYSTEMROOT",
        "XDG_RUNTIME_DIR",
    }
    with (root / log).open("xb") as stream:
        subprocess.run(
            args,
            env={k: v for k, v in os.environ.items() if k in keys},
            stdout=stream,
            stderr=subprocess.STDOUT,
            check=True,
            timeout=5400,
        )


def validate_image(path, width):
    with Image.open(path, formats=["PNG"]) as image:
        if (
            image.size != (width, width * 9 // 16)
            or image.mode != "RGB"
            or image.n_frames != 1
        ):
            raise ValueError("画面格式或尺寸错误")
        sample = image.resize((160, 90)).convert("L")
    values = ImageStat.Stat(sample)
    if values.stddev[0] < 3 or not 5 < values.mean[0] < 250:
        raise ValueError("近空白或曝光异常")
    return sample, {
        "mean": round(values.mean[0], 4),
        "sigma": round(values.stddev[0], 4),
        "sha256": digest(path),
    }


def video(root):
    previous = None
    stats = []
    for i in range(1, N + 1):
        sample, info = validate_image(root / "frames" / f"{i:04d}.png", 1280)
        if previous is not None:
            info["delta"] = round(
                ImageStat.Stat(ImageChops.difference(sample, previous)).mean[0], 5
            )
            if info["delta"] == 0:
                raise ValueError(f"第 {i} 帧没有变化")
        stats.append(info)
        previous = sample
    dest = root / "film.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-n",
            "-xerror",
            "-framerate",
            str(FPS),
            "-start_number",
            "1",
            "-i",
            root / "frames" / "%04d.png",
            "-frames:v",
            str(N),
            "-vf",
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
            "-colorspace",
            "bt709",
            "-color_range",
            "tv",
            "-c:v",
            "libx264",
            "-crf",
            "14",
            "-threads",
            "4",
            "-an",
            "-map_metadata",
            "-1",
            "-movflags",
            "+faststart",
            dest,
        ],
        check=True,
        timeout=360,
    )
    probe(dest, "运镜短片", N, False)
    return {
        "frames": N,
        "fps": FPS,
        "width": 1280,
        "height": 720,
        "sha256": digest(dest),
        "samples": stats,
    }


def assess(root):
    doc = json.loads(_read(root, "assembly.json", 8 * 1024**2))
    s = doc["settings"]
    check = json.loads(_read(root, "check.json", 8 * 1024**2))
    if (
        check["manifest_sha256"] != digest(root / "assembly.json")
        or check["blend_sha256"] != digest(root / "scene.blend")
        or check["frames"] != N
    ):
        raise ValueError("需要匹配的复开报告")
    result = {
        "step": s["kind"],
        "settings": s,
        "hashes": {
            "source": s["source_sha256"],
            "scene.blend": check["blend_sha256"],
            "direction.json": digest(root / "direction.json"),
        },
        "stills": {},
    }
    for name in ["start", "hero", "end"]:
        _, result["stills"][name] = validate_image(root / (name + ".png"), s["width"])
    if s["motion"]:
        result["video"] = video(root)
    save(root / "quality.json", result)
    return result


def build(
    plan,
    source,
    output,
    *,
    device="CPU",
    width=1920,
    samples=24,
    motion=False,
    film_samples=8,
    reference=False,
    drive=False,
):
    kind, raw = checked(plan)
    if drive and kind != "mill":
        raise ValueError("仅球磨机支持虚拟齿轮观察")
    if not source.is_file() or source.is_symlink() or source.suffix.lower() != ".blend":
        raise ValueError("仅接受已信任的本机原始 .blend 工程")
    if (
        device not in ("CPU", "METAL", "CUDA", "OPTIX", "HIP")
        or width not in (640, 960, 1280, 1920, 2560, 3840)
        or not 1 <= samples <= 256
        or not 1 <= film_samples <= 128
    ):
        raise ValueError("渲染设置有误")
    b = shutil.which("blender")
    if not b or (motion and not all(shutil.which(x) for x in ("ffmpeg", "ffprobe"))):
        raise ValueError("需要 Blender，动画另需 FFmpeg 和 ffprobe")
    root = output.absolute()
    root.mkdir(mode=0o700)
    settings = {
        "kind": kind,
        "device": device,
        "width": width,
        "samples": samples,
        "motion": motion,
        "film_width": 1280,
        "film_samples": film_samples,
        "reference": reference,
        "drive": drive,
        "source_sha256": digest(source),
    }
    save(root / "settings.json", settings)
    (root / "direction.json").write_bytes(raw)
    start = [b, "-b", "--factory-startup", "--disable-autoexec"]
    run_local(
        [*start, source.resolve(), "--python-exit-code", "1", "-P", WORKER, "--", root],
        root,
        "build.log",
    )
    if digest(source) != settings["source_sha256"]:
        raise ValueError("原件摘要变化，请检查源文件")
    run_local(
        [*start, "--python-exit-code", "1", "-P", CHECK, "--", root], root, "reopen.log"
    )
    result = assess(root)
    if motion:
        run_local(
            [
                *start,
                "--python-exit-code",
                "1",
                "-P",
                WORKER.with_name("blender_assembly_contacts.py"),
                "--",
                root,
            ],
            root,
            "contacts.log",
        )
        save(root / "verification.json", verify(root))
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("plan", "source", "output"):
        p.add_argument(k, type=Path)
    p.add_argument("--device", default="CPU")
    p.add_argument("--width", type=int, default=1920)
    p.add_argument("--samples", type=int, default=24)
    p.add_argument("--film-samples", type=int, default=8)
    p.add_argument("--motion", action="store_true")
    p.add_argument(
        "--drive", action="store_true", help="虚拟剖示大、小齿轮，生成独立教学工程"
    )
    p.add_argument(
        "--reference", action="store_true", help="相同运动和机位，保留原棚灯与表面"
    )
    try:
        data = build(**vars(p.parse_args()))
        print(
            data["step"],
            "工程复开与图像检查通过",
            data.get("video", {}).get("frames", 0),
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        p.exit(2, f"装配渲染未完成 · {exc}\n")


if __name__ == "__main__":
    main()
