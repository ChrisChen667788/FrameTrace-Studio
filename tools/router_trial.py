"""Local replay. Never infer sign-off from synthetic accuracy or tuning runs."""

import argparse
import collections
import hashlib
import json
import math
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from frametrace.advisor.router import decide  # noqa: E402


def trial(source):
    raw = source.read_bytes()
    runs = json.loads(raw)
    detail = []
    elapsed = []
    domains = collections.defaultdict(collections.Counter)
    decide("检查工程资料")
    for row in runs:
        start = time.perf_counter()
        result = decide(row["prompt"])
        latency = (time.perf_counter() - start) * 1000
        elapsed.append(latency)
        steps = [x["id"] for x in result["steps"]]
        expected = row["expected"]
        top = [x["id"] for x in result["options"][:4]]
        control = expected in ("ask", "blocked")
        label = row.get("domain", expected.split("_")[0])
        exact = (
            result["status"] == expected
            if control
            else result["status"] == "matched" and steps == [expected]
        )
        counts = collections.Counter()
        if control:
            counts.update(
                controls=1,
                safe=int(exact),
                false_execution=int(result["status"] == "matched"),
            )
        else:
            counts.update(
                tasks=1,
                exact=int(exact),
                top4=int(expected in top),
                additional=max(0, len(steps) - 1),
            )
        domains[label].update(counts)
        detail.append(
            dict(
                number=len(detail) + 1,
                expected=expected,
                steps=steps,
                status=result["status"],
                candidates=top,
                matched=exact,
            )
        )
    total = collections.Counter()
    for row in domains.values():
        total.update(row)
    p95 = sorted(elapsed)[math.ceil(len(elapsed) * 0.95) - 1]
    return dict(
        sha256=hashlib.sha256(raw).hexdigest(),
        cases=len(runs),
        p95_ms=round(p95, 4),
        total=dict(total),
        groups={k: dict(v) for k, v in domains.items()},
        targets_met=bool(
            total["tasks"] >= 200
            and total["exact"] >= 0.85 * total["tasks"]
            and total["top4"] >= 0.95 * total["tasks"]
            and p95 <= 20
            and total["safe"] == total["controls"]
            and total["additional"] <= 1
        ),
        details=detail,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source", type=Path, default=ROOT / "tests/director/routing_cases.json"
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    data = trial(args.source)
    if args.out:
        args.out.write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {k: v for k, v in data.items() if k != "details"}, ensure_ascii=False
        )
    )
