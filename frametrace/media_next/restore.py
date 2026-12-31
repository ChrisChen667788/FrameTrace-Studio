"""Restore proof covers offline in a fresh directory."""

import argparse
from pathlib import Path

from .source import rebuild


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, default=Path("reopened"))
    opts = parser.parse_args()
    with opts.archive.open("rb") as stream:
        outputs = rebuild(stream.read(48_000_001))
    opts.output.mkdir(exist_ok=False)
    for k, v in outputs.items():
        with (opts.output / (k + ".svg")).open("xb") as f:
            f.write(v)


if __name__ == "__main__":
    main()
