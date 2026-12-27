"""Optional offline retrieval trial, scored separately from task execution."""

import argparse
import json
from pathlib import Path
import sys
import time

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from frametrace.advisor.semantic import suggest  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--cases", type=Path, default=root / "tests/director/routing_cases.json"
    )
    args = parser.parse_args()
    if args.out.exists():
        parser.error("Use a new report path to keep earlier scores.")
    out = []
    for k, row in enumerate(json.loads(args.cases.read_text(encoding="utf-8"))):
        if row["expected"] in ("ask", "blocked"):
            continue
        t = time.perf_counter()
        top = suggest(row["prompt"])
        if not top:
            raise RuntimeError("本机语义模型不可用，停止计分")
        out.append(
            dict(
                i=k,
                expected=row["expected"],
                top=top,
                elapsed=round((time.perf_counter() - t) * 1000, 3),
            )
        )
    args.out.write_text(json.dumps(out), encoding="utf-8")
    print(
        "BGE",
        len(out),
        sum(r["expected"] == r["top"][0]["id"] for r in out),
        sum(r["expected"] in [v["id"] for v in r["top"]] for r in out),
    )


if __name__ == "__main__":
    main()
