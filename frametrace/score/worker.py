"""ACE worker bootstrap for removable drives. Executed only by ACE's own MLX Python.

Materialize checkpoint arrays before the first Metal computation. With lazy file
reads, a slow volume can otherwise keep the first GPU command waiting long
enough to hit the system watchdog. Never cast or quantize the arrays.
"""

import os
import runpy
import sys
from pathlib import Path


def eager_reader(mx):
    load = mx.load

    def read(file, *args, **kwargs):
        if (
            not isinstance(file, (str, os.PathLike))
            or Path(file).suffix != ".safetensors"
        ):
            return load(file, *args, **kwargs)
        kwargs["stream"] = mx.cpu
        arrays = load(file, *args, **kwargs)
        mx.eval(arrays[0] if isinstance(arrays, tuple) else arrays)
        return arrays

    return read


def main():
    if (
        len(sys.argv) < 3
        or sys.argv[1] != "-m"
        or sys.argv[2] not in {"acemusic.backend.mlx.lm", "acemusic.backend.mlx.worker"}
    ):
        raise SystemExit("Unsupported ACE worker")
    import mlx.core as mx

    sys.path.insert(0, os.getcwd())
    mx.load = eager_reader(mx)
    sys.argv = sys.argv[2:]
    runpy.run_module(sys.argv[0], run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    main()
