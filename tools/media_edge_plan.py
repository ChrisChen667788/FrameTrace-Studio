"""Offline typed workflow preflight. Emit a private JSON plan to standard output."""

import argparse
import json
from pathlib import Path

from frametrace.advisor.media_edges import workflow
from tools.cg_cast import load


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nodes", type=Path)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--artifacts", type=Path)
    parser.add_argument("--record", action="store_true")
    a = parser.parse_args()
    result = workflow(
        load(a.nodes, 4_000_000),
        load(a.previous, 1_000_000) if a.previous else None,
        a.artifacts,
        record=a.record,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
