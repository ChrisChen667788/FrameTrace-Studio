"""Local model comparison. Only sanitized image bytes and one fixed question leave this process."""

import argparse
import hashlib
import json
import random
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from frametrace.cinema_vision import (
    _check_model,
    _decode,
    _file,
    _frame,
    prompt,
    review,
)
from tools.cinema_challenge import EXPECT, WORKER, digest, score
from tools.direct_scene import save


def _manifests(root):
    if root.is_symlink():
        raise ValueError("题库不能使用符号链接")
    return tuple(
        _file(root / name, 1048576) for name in ("protocol.json", "verified.json")
    )


def _prepare(root, manifests):
    protocol, records = map(_decode, manifests)
    if (
        protocol.get("expected") != EXPECT
        or protocol.get("worker") != digest(WORKER)
        or protocol.get("prompt") != prompt("rotor")
        or set(records) != set(EXPECT)
    ):
        raise ValueError("原始协议或题库不匹配")
    pixels = {}
    for case in EXPECT:
        frame = root / case / "frame.png"
        if frame.parent.is_symlink() or not isinstance(records[case], dict):
            raise ValueError("题库目录或条目无效")
        try:
            info, _ = _frame(frame)
        except (OSError, Image.DecompressionBombError):
            raise ValueError("试片不是可读的 PNG") from None
        if (
            info["size"] != [640, 360]
            or info["sha256"] != records[case].get("sha256")
            or info["input_sha256"] in pixels
        ):
            raise ValueError("试片变更或重复")
        pixels[info["input_sha256"]] = (case, frame, info)
    return pixels


def prepare(root):
    return _prepare(root, _manifests(root))


def _checked_bytes(frame, info):
    if frame.parent.is_symlink():
        raise ValueError("题库目录已变更")
    data = _file(frame, 32 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != info["sha256"]:
        raise ValueError("评分前检测到试片被替换")
    return data


def run(root, output, model, port):
    _check_model(model)
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("需使用非特权本机端口")
    manifests = _manifests(root)
    pixels = _prepare(root, manifests)
    order = sorted(pixels)
    random.Random(138).shuffle(order)
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    save(
        output / "locked.json",
        {
            "model": model,
            "port": port,
            "input": order,
            "source": hashlib.sha256(manifests[0]).hexdigest(),
            "verification": hashlib.sha256(manifests[1]).hexdigest(),
            "question": hashlib.sha256(prompt("rotor").encode()).hexdigest(),
            "policy": "one_attempt_per_frame_including_control",
        },
    )
    reports, seconds = {}, []
    for i, key in enumerate(order):
        case, frame, info = pixels[key]
        # Bind the request to checked bytes even if a render is replaced while
        # the local daemon is loading. Neither case names nor failures are sent.
        with TemporaryDirectory(prefix="ft-blind-") as temp:
            snapshot = Path(temp) / "frame.png"
            snapshot.write_bytes(_checked_bytes(frame, info))
            start = time.monotonic()
            try:
                report = review("rotor", [snapshot], ollama=model, port=port)
            except ValueError:
                save(
                    output / f"{i}.failure.json",
                    {"failure": "unusable_response", "input": key},
                )
                report = None
            seconds.append(round(time.monotonic() - start, 3))
        _checked_bytes(frame, info)
        if report is not None:
            if any(report["frames"][0].get(k) != v for k, v in info.items()):
                raise ValueError("评分前检测到试片被替换")
            save(output / f"{i}.json", report)
        reports[case] = report
    if _manifests(root) != manifests:
        raise ValueError("评分前检测到协议或题库清单变化")
    for _, frame, info in pixels.values():
        _checked_bytes(frame, info)
    result = score(reports) | {
        "model": model,
        "wall_seconds": seconds,
        "case_order": [pixels[key][0] for key in order],
        "signed_off": False,
    }
    save(output / "results.json", result)
    return result


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--ollama", required=True)
    ap.add_argument("--port", type=int, default=11434)
    args = ap.parse_args()
    print(
        json.dumps(
            run(args.root, args.output, args.ollama, args.port), ensure_ascii=False
        )
    )
