"""Checkpointed local Cycles rendering. Only verified, decoded chunks are reusable."""

import contextlib
import fcntl
import hashlib
import json
import math
import os
import shutil
import subprocess
import time
import uuid
from contextvars import ContextVar
from pathlib import Path
from statistics import median

from PIL import Image

from .fusion import LENGTH, NAMES, moment, sha
from .storage_profile import storage_root

_lock_fds = ContextVar("lock_fds", default=())
GiB = 1024**3
DRIVER = Path(__file__).resolve().parents[1] / "tools/blender_cg_strip.py"
FPS = 24
RESERVE = 4 * GiB
PRESETS = {"check": (960, 4), "hd": (1920, 24), "uhd": (3840, 32), "fine": (3840, 64)}


def digest(data):
    return hashlib.sha256(
        json.dumps(
            data, sort_keys=True, allow_nan=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def write(path, doc):
    temp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    with temp.open("x") as f:
        json.dump(doc, f, ensure_ascii=False, allow_nan=False)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)


def read(path):
    if path.is_symlink() or path.stat().st_size > 4 * 1024**2:
        raise ValueError("invalid receipt")
    return json.loads(path.read_bytes())


def batches(first, last, step):
    moment(first)
    moment(last)
    if last < first or type(step) != int or not 1 <= step <= 24:
        raise ValueError("invalid chunk range")
    while first <= last:
        end = min(last, first + step - 1, 240 * ((first - 1) // 240 + 1))
        yield list(range(first, end + 1))
        first = end + 1


def estimate(n, width, seconds, bytes_per_sec=12500000):
    if type(n) != int or not 1 <= n <= LENGTH or width not in (960, 1280, 1920, 3840):
        raise ValueError("bad estimate")
    if (
        not seconds
        or not all(0 < s < 86400 for s in seconds)
        or not 0 < bytes_per_sec <= 100000000
    ):
        raise ValueError("bad observations")
    per_frame = width * (width * 9 // 16) * 6 + 2**20
    return {
        "median_seconds": median(seconds),
        "remaining_seconds": median(seconds) * n,
        "reserve_bytes": RESERVE,
        "working_bytes": per_frame * min(24, n),
        "estimated_output_bytes": math.ceil(n / FPS * bytes_per_sec),
    }


def recipe(scene, cache, expected, preset, first=1, last=LENGTH, step=12):
    spans = list(batches(first, last, step))
    if preset not in PRESETS or scene.suffix != ".blend" or sha(scene) != expected:
        raise ValueError("wrong master or profile")
    width, spp = PRESETS[preset]
    cfg = {
        "schema": 1,
        "width": width,
        "spp": spp,
        "preset": preset,
        "blend": expected,
        "map": sha(cache / "work/preview/frames.json"),
        "physics": sha(cache / "physics/input.json"),
        "driver": sha(DRIVER),
        "fps": 24,
        "ranges": [[r[0], r[-1]] for r in spans],
    }
    return cfg | {"job": digest(cfg)}


@contextlib.contextmanager
def exclusive(folder):
    lock = folder / "run.lock"
    if lock.is_symlink():
        raise ValueError("invalid lock")
    with lock.open("a+b") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("已有渲染进程使用此目录") from exc
        token = _lock_fds.set((*_lock_fds.get(), stream.fileno()))
        try:
            yield
        finally:
            _lock_fds.reset(token)


def run_child(*args, check=False, **kwargs):
    # Keep the lease if the parent exits while a native writer is still active.
    return subprocess.run(*args, check=check, pass_fds=_lock_fds.get(), **kwargs)


def checked_volume():
    """Retry only diskutil timeouts; no writes until verification succeeds."""
    for attempt in range(3):
        try:
            return storage_root()
        except subprocess.TimeoutExpired:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def guard(path, required, volume):
    if path.resolve() != path or path.stat().st_dev != volume:
        raise OSError("workspace changed")
    if shutil.disk_usage(path).free < required:
        raise OSError("空间不足，保留已验证片段")
    if shutil.disk_usage(Path.home()).free < 3 * GiB:
        raise OSError("内置盘空间不足")


def check_image(file, frame, cfg):
    if file.is_symlink():
        raise ValueError("frame link")
    camera = NAMES[moment(frame)[0]]
    with Image.open(file, formats=["PNG"]) as img:
        if (
            img.size != (cfg["width"], cfg["width"] * 9 // 16)
            or img.mode != "RGB"
            or int(img.info.get("Frame", -1)) != frame
            or img.info.get("Camera", "").split()[-1:] != [camera]
            or int(img.info.get("cycles.ViewLayer.samples", -1)) != cfg["spp"]
        ):
            raise ValueError(f"错帧、机位或采样不符 F{frame}")
        img.load()
        small = img.resize((96, 54)).convert("L")
        low, high = small.getextrema()
        if high <= 5 or low >= 251 or high - low < 6:
            raise ValueError("blank or clipped frame")
        hist = small.histogram()
        return {
            "black_pct": round(100 * sum(hist[:6]) / 5184, 3),
            "white_pct": round(100 * sum(hist[251:]) / 5184, 3),
            "luma": round(sum(i * x for i, x in enumerate(hist)) / 5184, 3),
            "pixel": hashlib.sha256(img.tobytes()).hexdigest(),
        }


def frame_record(folder, idx, cfg):
    file = folder / f"{idx:04d}.png"
    rec = read(file.with_suffix(".json"))
    if (
        rec["job"] != cfg["job"]
        or rec["frame"] != idx
        or rec["camera"] != NAMES[moment(idx)[0]]
        or rec["sha256"] != sha(file)
        or rec["engine"] != "CYCLES"
        or rec["spp_limit"] != cfg["spp"]
        or rec["width"] != cfg["width"]
        or not 0 < rec["seconds"] < 86400
    ):
        raise ValueError("frame record and rendered image disagree")
    return rec | check_image(file, idx, cfg)


def checked(records, indices):
    if [row["frame"] for row in records] != indices:
        raise ValueError("frame order changed")
    if len({r["pixel"] for r in records}) != len(records):
        raise ValueError("duplicate source frame")


def call(command):
    return run_child(command, check=True, stdout=subprocess.PIPE).stdout


def inspect_video(clip, width, count, pix_fmt=None):
    if clip.is_symlink():
        raise ValueError("invalid film link")
    raw = call(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height,r_frame_rate,pix_fmt:frame=best_effort_timestamp_time",
            "-of",
            "json",
            str(clip),
        ]
    )
    data = json.loads(raw)
    st = data["streams"][0]
    pts = [float(r["best_effort_timestamp_time"]) for r in data["frames"]]
    if (
        st["width"] != width
        or st["height"] * 16 != width * 9
        or st["r_frame_rate"] != "24/1"
        or (pix_fmt and st["pix_fmt"] != pix_fmt)
        or len(pts) != count
        or not all(abs(t - i / FPS) < 0.0001 for i, t in enumerate(pts))
    ):
        raise ValueError("解码帧数、画幅、格式或时间戳不符")
    return st | {"decoded": count}


def decoded_error(clip, folder, indices):
    # Reject same-duration but visually unrelated video. Frame numbers also checked in source metadata.
    raw = call(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-i",
            str(clip),
            "-vf",
            "scale=96:54:flags=area,format=gray",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    stride = 96 * 54
    if len(raw) != stride * len(indices):
        raise ValueError("short decode")
    scores = []
    for j, f in enumerate(indices):
        with Image.open(folder / f"{f:04d}.png") as source:
            truth = source.convert("L").resize((96, 54), Image.Resampling.BOX).tobytes()
        measured = raw[j * stride : (j + 1) * stride]
        scores.append(
            round(
                sum(abs(a - b) for a, b in zip(truth, measured, strict=True)) / stride,
                4,
            )
        )
    if max(scores) > 10:
        raise ValueError("decoded picture differs from source")
    return scores


def encode(folder, indices, target, width):
    tmp = target.with_suffix(".partial.mp4")
    call(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-framerate",
            "24",
            "-start_number",
            str(indices[0]),
            "-i",
            str(folder / "%04d.png"),
            "-frames:v",
            str(len(indices)),
            "-vf",
            "scale=out_color_matrix=bt709:out_range=tv,format=yuv444p10le",
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-preset",
            "fast",
            "-crf",
            "13",
            "-g",
            "24",
            "-bf",
            "0",
            "-colorspace",
            "bt709",
            "-color_trc",
            "bt709",
            "-color_primaries",
            "bt709",
            "-video_track_timescale",
            "24000",
            "-movflags",
            "faststart",
            str(tmp),
        ]
    )
    info = inspect_video(tmp, width, len(indices), "yuv444p10le")
    errors = decoded_error(tmp, folder, indices)
    tmp.replace(target)
    return info | {
        "luma_mae": errors,
        "bytes": target.stat().st_size,
        "sha256": sha(target),
    }


def receipt(root, cfg, frames):
    name = f"{frames[0]:04d}-{frames[-1]:04d}"
    done = root / (name + ".json")
    if not done.exists():
        return None
    doc = read(done)
    movie = root / (name + ".mp4")
    payload = {k: v for k, v in doc.items() if k != "digest"}
    if (
        doc["digest"] != digest(payload)
        or doc["job"] != cfg["job"]
        or movie.is_symlink()
        or doc["clip"]["sha256"] != sha(movie)
        or doc["clip"]["decoded"] != len(frames)
    ):
        raise ValueError("缓存片段已改变，拒绝复用")
    checked(doc["source"], frames)
    return doc


def seal(root, cfg, stage, frames):
    name = f"{frames[0]:04d}-{frames[-1]:04d}"
    recs = [frame_record(stage, f, cfg) for f in frames]
    checked(recs, frames)
    target = root / (name + ".mp4")
    if target.is_symlink():
        raise ValueError("clip link")
    if target.exists():
        # Interrupted after encoding, before receipt. Retain unclaimed data;
        # only fully verified source frames can replace the orphan.
        target.rename(root / (name + ".unverified-" + uuid.uuid4().hex + ".mp4"))
    info = encode(stage, frames, target, cfg["width"])
    payload = {"job": cfg["job"], "source": recs, "clip": info}
    write(target.with_suffix(".json"), payload | {"digest": digest(payload)})
    return receipt(root, cfg, frames)


def concat(root, cfg):
    listing = []
    pixels = set()
    count = 0
    for a, b in cfg["ranges"]:
        row = receipt(root, cfg, list(range(a, b + 1)))
        if not row:
            raise ValueError("片段缺失，禁止合成")
        for record in row["source"]:
            if record["pixel"] in pixels:
                raise ValueError("duplicate source across chunks")
            pixels.add(record["pixel"])
        listing.append(f"file '{a:04d}-{b:04d}.mp4'\n")
        count += b - a + 1
    path = root / "timeline.txt"
    path.write_text("".join(listing))
    tmp = root / "assembly.partial.mp4"
    call(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "1",
            "-i",
            str(path),
            "-c:v",
            "copy",
            "-video_track_timescale",
            "24000",
            "-movflags",
            "faststart",
            str(tmp),
        ]
    )
    info = inspect_video(tmp, cfg["width"], count, "yuv444p10le")
    tmp.replace(root / "assembly.mp4")
    return info | {"sha256": sha(root / "assembly.mp4")}


def render_segment(scene, blender, cfg, jobdir, frames):
    stage = jobdir / "staging"
    stage.mkdir(exist_ok=True)
    if stage.is_symlink():
        raise ValueError("invalid staging directory")
    todo = []
    for f in frames:
        png = stage / f"{f:04d}.png"
        if png.with_suffix(".json").exists():
            frame_record(stage, f, cfg)
        else:
            if png.exists():
                png.rename(stage / (png.name + ".unverified-" + uuid.uuid4().hex))
            todo.append(f)
    if not todo:
        return
    config = stage / "config.json"
    write(
        config, cfg | {"frames": todo, "volume": jobdir.stat().st_dev, "floor": RESERVE}
    )
    with (jobdir / "render.log").open("ab") as log:
        run_child(
            [
                "nice",
                "-n",
                "10",
                str(blender),
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                str(scene),
                "--python-exit-code",
                "2",
                "-P",
                str(DRIVER),
                "--",
                str(config),
            ],
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )


def run(root, scene, blender, cfg, managed=True, resume=False):
    root = root.absolute()
    if root.is_symlink():
        raise ValueError("invalid destination")
    root.mkdir(exist_ok=True, mode=0o700)
    status = root / "status.json"
    started = time.time()
    with exclusive(root):
        p = root / "plan.json"
        if p.exists():
            if read(p) != cfg:
                raise ValueError("工程、渲染设置或分段方式已改变，请使用新目录")
        elif len(list(root.iterdir())) > 1:
            raise ValueError("destination is not empty")
        else:
            write(p, cfg)
        if resume:
            (root / "PAUSE").unlink(missing_ok=True)
            last = read(status) if status.exists() else {}
            if last.get("state") == "assembled":
                movie = root / "assembly.mp4"
                if (
                    last["job"] != cfg["job"]
                    or movie.is_symlink()
                    or last["film"]["sha256"] != sha(movie)
                    or not all(
                        receipt(root, cfg, list(range(a, b + 1)))
                        for a, b in cfg["ranges"]
                    )
                ):
                    raise ValueError("拼接结果或分段发生变化，请先复核")
                return
        total = sum(b - a + 1 for a, b in cfg["ranges"])
        done = 0
        costs = []

        def update(state, **extra):
            write(
                status,
                {
                    "job": cfg["job"],
                    "state": state,
                    "verified": done,
                    "requested": total,
                    "started": started,
                    "updated": time.time(),
                    "estimate_s": (total - done) * median(costs) if costs else None,
                    "signed_off": False,
                    **extra,
                },
            )

        volume = root.stat().st_dev
        try:
            for a, b in cfg["ranges"]:
                span = list(range(a, b + 1))
                if managed:
                    base = checked_volume()
                    if (
                        not base
                        or not root.is_relative_to(base / "render")
                        or base.stat().st_dev != volume
                    ):
                        raise OSError("外盘不可用")
                guard(
                    root, RESERVE + len(span) * (cfg["width"] ** 2 * 4 + 2**20), volume
                )
                prev = receipt(root, cfg, span)
                if not prev:
                    if (root / "PAUSE").exists():
                        update("paused")
                        return
                    if sha(DRIVER) != cfg["driver"] or sha(scene) != cfg["blend"]:
                        raise ValueError("driver or scene changed")
                    if (
                        managed
                        and "Battery Power"
                        in call(["/usr/bin/pmset", "-g", "batt"])
                        .decode()
                        .splitlines()[0]
                    ):
                        update("on-battery")
                        return
                    update("rendering", active=[a, b])
                    render_segment(scene, blender, cfg, root, span)
                    if (root / "PAUSE").exists():
                        update("paused")
                        return
                    prev = seal(root, cfg, root / "staging", span)
                    for f in span:
                        for ext in ("png", "json"):
                            (root / "staging" / f"{f:04d}.{ext}").unlink()
                costs.extend(r["seconds"] for r in prev["source"])
                done += len(span)
                update("verified")
            guard(
                root,
                RESERVE + sum(p.stat().st_size for p in root.glob("????-????.mp4")),
                volume,
            )
            update("assembled", film=concat(root, cfg))
        except Exception as err:
            if not managed or (
                checked_volume() == root.parent.parent and root.stat().st_dev == volume
            ):
                update("interrupted", reason=type(err).__name__)
            raise
