"""Build a pixel manifest, explicitly review via local Ollama, or replay an existing review."""

import argparse
import json
import os
from pathlib import Path

from PIL import Image

from frametrace.cinema_vision import SUBJECTS, review


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="工业渲染审片。默认仅生成图像清单，显式指定 --ollama 才发往本机。"
    )
    parser.add_argument("--shot", choices=sorted(SUBJECTS), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--port", type=int, default=11434, help="本机 Ollama 端口")
    route = parser.add_mutually_exclusive_group()
    route.add_argument("--ollama", help="已安装的本机视觉模型，例如 qwen3.5:0.8b")
    route.add_argument("--replay", type=Path, help="与镜头和图片顺序绑定的审片文件")
    parser.add_argument("images", nargs="+", type=Path)
    args = parser.parse_args(argv)
    try:
        fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        parser.error("无法独占新输出文件，请检查路径或改用新文件名")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            doc = review(
                args.shot,
                args.images,
                ollama=args.ollama,
                replay=args.replay,
                port=args.port,
            )
            json.dump(doc, out, allow_nan=False, ensure_ascii=False, indent=2)
            out.write("\n")
    except (OSError, ValueError, Image.DecompressionBombError):
        args.output.unlink(missing_ok=True)
        parser.error("审片失败，请检查输入、模型或回放文件")
    print(json.dumps({"mode": doc["receipt"]["mode"], "proposal": doc["proposal"]}))


if __name__ == "__main__":
    main()
