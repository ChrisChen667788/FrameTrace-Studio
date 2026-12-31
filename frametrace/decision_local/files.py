"""Private staging and local evidence files."""

import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from ..decision_next import check


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def emit(path, data):
    with path.open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")


@contextmanager
def output(destination):
    target = Path(destination).absolute()
    check(not target.exists() and not target.is_symlink(), "请选择全新的输出目录")
    with TemporaryDirectory(dir=target.parent) as tmp:
        stage = Path(tmp) / "output"
        stage.mkdir(mode=0o700)
        yield stage
        check(not target.exists() and not target.is_symlink(), "目标已被占用")
        stage.rename(target)
