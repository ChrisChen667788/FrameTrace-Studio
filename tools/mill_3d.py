"""Export a bounded synthetic 3-D wet grinding example without a renderer."""

import argparse
import hashlib
import json
from pathlib import Path

from frametrace.mill_3d import simulate


def export(path, **options):
    if path.exists() or path.is_symlink():
        raise FileExistsError("输出已存在，须另选新文件")
    trial = simulate(**options)
    data = json.dumps(trial, allow_nan=False, separators=(",", ":")).encode()
    with path.open("xb") as handle:
        handle.write(data)
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "stats": trial["stats"],
        "frames": len(trial["frames"]),
        "calibrated": False,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=Path)
    cli.add_argument("--frames", type=int, default=72)
    cli.add_argument("--cells", type=int, default=10)
    cli.add_argument("--substeps", type=int, default=20)
    cli.add_argument("--seed", type=int, default=17)
    cli.add_argument("--drag", type=float, default=3.0)
    cli.add_argument("--strain", type=float, default=0.018)
    cli.add_argument("--omega", type=float, default=2.25)
    args = vars(cli.parse_args())
    path = args.pop("output")
    print(json.dumps(export(path, **args), indent=2))


if __name__ == "__main__":
    main()
