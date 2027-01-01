"""Match the original mill and turbine to recorded producer inputs without loading Blender."""

import argparse
import json
import re
from pathlib import Path

from frametrace.cg_render import read
from frametrace.fusion import sha


def inspect(settings, source, kind):
    rec = read(settings)
    expected = rec.get("source_sha256")
    if (
        kind not in ("mill", "turbine")
        or rec.get("kind") != kind
        or not isinstance(expected, str)
        or not re.fullmatch("[a-f0-9]{64}", expected)
    ):
        raise ValueError("装配回执类型或来源摘要不符")
    if source is None or not source.exists():
        return "missing"
    if (
        not source.is_absolute()
        or not source.is_file()
        or source.is_symlink()
        or source.resolve() != source
        or source.suffix.lower() != ".blend"
    ):
        return "invalid"
    if sha(source) == expected:
        return "matched"
    derived = settings.parent / "scene.blend"
    if derived.is_file() and not derived.is_symlink() and sha(source) == sha(derived):
        return "derived"
    return "mismatch"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    for key in ("mill", "turbine"):
        parser.add_argument("--" + key, type=Path)
    a = parser.parse_args()
    out = {
        k: inspect(a.archive / ("original-" + k) / "settings.json", getattr(a, k), k)
        for k in ("mill", "turbine")
    }
    print(json.dumps({"inputs": out, "signed_off": False}))
    if set(out.values()) != {"matched"}:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
