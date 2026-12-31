"""Run with python -B -m tests.pipeline_registry.cold_start on a finished install."""

import json
import math
import platform
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from time import perf_counter_ns

from frametrace.pipeline_registry import Registry

# Every run imports the registry from scratch and validates the three public lists.
# The audit hook fails the run even if a network error gets caught in application code.
CHILD = """
import sys
events = []
def stop(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        events.append(event)
        raise RuntimeError("Unexpected startup I/O")
sys.addaudithook(stop)
from frametrace.pipeline_registry import Registry
catalog = Registry(sys.argv[1]).catalog()
if (events or catalog["revision"] != 1 or len(catalog["capabilities"]) != 16
    or len(catalog["endpoints"]) != 510 or len(catalog["versions"]) != 510
    or catalog["sent"] or len(catalog["changes"][0]["added"]) != 500):
    raise RuntimeError("Unexpected cold start state")
import json
print(json.dumps({
    "socket_events": sum(name.startswith("socket.") for name in events),
    "subprocesses_started_by_child": sum(name in {"subprocess.Popen", "os.system"} for name in events),
    "revision": catalog["revision"],
}))
"""


def measure():
    timings, receipts = [], []
    with tempfile.TemporaryDirectory() as folder:
        registry = Registry(Path(folder))
        batch = [
            {
                "id": f"studio_{i}",
                "label": "内网工作室",
                "version": "2.1",
                "protocol": "http" if i % 2 else "job",
                "model": "LocalStudio",
                "zone": "lan",
                "steps": ["motion", "render"],
                "address": f"http://10.0.0.1:18560/Worker/{i}",
                "auth_ref": "broker.local",
            }
            for i in range(500)
        ]
        check = registry.install(batch, revision=0, check_only=True)
        installed = registry.install(batch, revision=0, expected_digest=check["digest"])
        for _ in range(100):
            start = perf_counter_ns()
            result = subprocess.run(
                [sys.executable, "-B", "-c", CHILD, folder],
                check=True,
                text=True,
                stdout=subprocess.PIPE,
                timeout=15,
            )
            timings.append(round((perf_counter_ns() - start) / 1e6, 3))
            receipt = json.loads(result.stdout)
            if receipt["revision"] != installed["revision"]:
                raise RuntimeError("Invalid child receipt")
            receipts.append(receipt)
        rollback = registry.install([], revision=1, restore=0)
        after = registry.catalog()
        if after["revision"] != 2 or len(after["endpoints"]) != 10:
            raise RuntimeError("Rollback did not restore defaults")

    return {
        "platform": [platform.system(), platform.machine(), platform.python_version()],
        "scope": "new Python subprocess from spawn to exit; OS page cache not cleared",
        "audit": "child Python audit hooks active before registry import",
        "socket_events": sum(x["socket_events"] for x in receipts),
        "subprocesses_started_by_child": sum(
            x["subprocesses_started_by_child"] for x in receipts
        ),
        "preflight": check,
        "install": installed,
        "rollback": rollback,
        "log": after["changes"],
        "count": len(timings),
        "p50_ms": round(statistics.median(timings), 3),
        "p95_ms": sorted(timings)[math.ceil(0.95 * len(timings)) - 1],
        "max_ms": max(timings),
        "samples_ms": timings,
    }


if __name__ == "__main__":
    report = measure()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["p95_ms"] > 2000:
        raise SystemExit("P95 above 2 s")
