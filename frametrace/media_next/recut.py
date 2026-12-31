"""Replace precisely one cut in a reviewed, local plate. Never launch the scene."""

import hashlib
import subprocess
import threading
from contextlib import closing
from fractions import Fraction
from pathlib import Path

from ..advisor.datafilm import check, integer
from .exchange import REBUILD, remux, validate_content
from .local import (
    FF,
    decode,
    frame_times,
    local_file,
    read_json,
    save,
    sha,
    stage,
    streams,
)


def recut(folder, replacement, start, output):
    root = Path(folder).resolve(strict=True)
    pins = {name: sha(local_file(root / name)) for name in REBUILD}
    validate_content(root, "rebuild")
    plan = read_json(root / "review.json")["contract"]["video"]
    original = root / "plate.mp4"
    new = local_file(replacement)
    new_pin = sha(new)
    base, sound = streams(original)
    patch, other = streams(new)
    check(
        not sound
        and not other
        and all(base[k] == patch[k] for k in ("width", "height", "avg_frame_rate")),
        "替换片须静音且尺寸、帧率一致",
    )
    n = integer(plan["frames"], 1, 864000)
    start = integer(start, 0, n - 1)
    boundaries = sorted(set(plan.get("cuts", [0])) | {n})
    check(
        start in boundaries
        and n == int(base["nb_frames"])
        and Fraction(plan["fps"]) == Fraction(base["avg_frame_rate"]),
        "只可从原片切点开始",
    )
    end = boundaries[boundaries.index(start) + 1]
    check(
        end - start == int(patch["nb_frames"])
        and frame_times(original, base) is None
        and frame_times(new, patch) is None,
        "要求完整等长恒定帧率镜头",
    )
    with stage(output) as tmp:
        out = tmp / "plate.mp4"
        args = [
            *FF,
            "-v",
            "error",
            "-f",
            "rawvideo",
            "-pixel_format",
            "rgb24",
            "-video_size",
            f"{base['width']}x{base['height']}",
            "-framerate",
            base["avg_frame_rate"],
            "-i",
            "pipe:0",
            "-c:v",
            "libx264rgb",
            "-threads",
            "2",
            "-crf",
            "0",
            str(out),
        ]
        expected = hashlib.sha256()
        before = hashlib.sha256()
        changed = count = 0
        with (
            closing(decode(original, base)) as old,
            closing(decode(new, patch)) as repl,
            subprocess.Popen(args, stdin=subprocess.PIPE) as proc,
        ):
            deadline = threading.Timer(7200, proc.kill)
            deadline.start()
            try:
                for i, frame in enumerate(old):
                    before.update(hashlib.sha256(frame).digest())
                    if start <= i < end:
                        revised = next(repl, None)
                        check(revised is not None, "替换片提前结束")
                        changed += int(revised != frame)
                        frame = revised
                    expected.update(hashlib.sha256(frame).digest())
                    proc.stdin.write(frame)
                    count = i + 1
                proc.stdin.close()
                check(
                    proc.wait() == 0
                    and count == n
                    and next(repl, None) is None
                    and changed,
                    "替换失败、长度不符或无变化",
                )
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    proc.kill()
        check(
            before.hexdigest()
            == read_json(root / "review.json")["video"]["rgb_sequence_sha256"],
            "底片不属于原复核记录",
        )
        master = remux(out, root / "mix.wav", tmp / "render")
        movie = tmp / "render" / "master.mov"
        current, audio = streams(movie)
        actual = hashlib.sha256()
        for frame in decode(movie, current):
            actual.update(hashlib.sha256(frame).digest())
        check(
            actual.digest() == expected.digest()
            and len(audio) == 1
            and int(current["nb_frames"]) == n
            and frame_times(movie, current) is None,
            "复核未通过，镜外画面或时间轴有变化",
        )
        check(
            all(sha(root / name) == sig for name, sig in pins.items())
            and sha(new) == new_pin,
            "改镜期间源件变化",
        )
        report = {
            "source": pins["movie.mov"],
            "replacement": new_pin,
            "frames": n,
            "range": [start, end],
            "changed": changed,
            "unchanged_outside": n - (end - start),
            "rgb_sequence_sha256": actual.hexdigest(),
            "pcm24": master["pcm24"],
            "master": master["master"],
            "state": "draft",
            "independent_acceptance": False,
        }
        save(tmp / "change.json", report)
    return report
