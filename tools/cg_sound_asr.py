"""Independent CPU transcription of the actual edited track, no TTS prompt or hints."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from frametrace.cg_sound import FPS, RATE, SPF, asr_review, cues_of, digest


def review(track, srt, local, terms):
    if not local.is_dir() or not all(
        (local / x).is_file() for x in ("config.yaml", "model.pt", "tokens.json")
    ):
        raise ValueError("需要本机已核验的语音识别模型目录")
    import numpy as np
    import torch
    from funasr import AutoModel

    torch.set_num_threads(1)
    torch.set_num_interop_threads(1)
    cues = cues_of(srt.read_text("utf-8"))
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-nostdin",
        "-threads",
        "1",
        "-i",
        str(track),
        "-map",
        "0:a:0",
        "-ar",
        str(RATE),
        "-ac",
        "1",
        "-f",
        "f32le",
        "-",
    ]
    source = np.frombuffer(subprocess.check_output(cmd, timeout=90), "<f4")
    if len(source) < cues[-1][1] * SPF:
        raise ValueError("音轨提前结束")
    asr = AutoModel(
        model=str(local.resolve()),
        device="cpu",
        disable_update=True,
        disable_pbar=True,
        ncpu=1,
        trust_remote_code=False,
    )
    observed = []
    script = []
    for i, (a, b, text) in enumerate(cues, 1):
        window = source[a * SPF : b * SPF]
        samples = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-threads",
                "1",
                "-f",
                "f32le",
                "-ac",
                "1",
                "-ar",
                str(RATE),
                "-i",
                "pipe:0",
                "-ar",
                "16000",
                "-f",
                "f32le",
                "-",
            ],
            input=window.tobytes(),
            capture_output=True,
            timeout=20,
            check=True,
        )
        answer = asr.generate(
            input=np.frombuffer(samples.stdout, "<f4").copy(),
            disable_pbar=True,
            batch_size=1,
            hotword=None,
        )[0]
        observed.append({"id": i, "observed": answer["text"]})
        script.append({"id": i, "text": text})
    return asr_review(script, observed, terms) | {
        "audio": digest(track),
        "srt": digest(srt),
        "model": digest(local / "model.pt"),
        "fps": FPS,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("track", "srt", "model", "out"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--term", action="append", default=[])
    args = parser.parse_args()
    if args.out.exists():
        parser.error("输出已存在")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="1")

    def offline(event, _):
        if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}:
            raise PermissionError("仅支持离线语音复查")

    sys.addaudithook(offline)
    data = review(args.track, args.srt, args.model, args.term)
    with args.out.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


if __name__ == "__main__":
    main()
