"""Build a pinned catalog-only BGE matrix without storing any project or query."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from frametrace.advisor.semantic import _model_dir, _worker_command, index_documents
from frametrace.advisor.semantic_worker import _header


def build(target):
    if target.is_symlink() or target.exists():
        raise ValueError("请选择一个全新的索引文件")
    _, docs = index_documents()
    command, env = _worker_command(
        os.getenv("FT_ADVISOR_EMBED_PYTHON") or sys.executable, _model_dir()
    )
    result = subprocess.run(
        [*command, "--prepare-index"],
        env=env,
        input=json.dumps(docs, ensure_ascii=False).encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=180,
        check=False,
    )
    raw = result.stdout
    header = _header(docs)
    if (
        result.returncode
        or not raw.startswith(header)
        or len(raw) != len(header) + len(docs) * 1024 * 4
    ):
        raise ValueError("索引准备失败，请检查本机模型快照和隔离解释器")
    with target.open("xb") as file:
        file.write(raw)
    return {
        "documents": len(docs),
        "bytes": len(raw),
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        print(json.dumps(build(args.output)))
    except (ValueError, OSError, subprocess.TimeoutExpired) as error:
        parser.error(str(error))
