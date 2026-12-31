"""Time 100 distinct 1 MiB material forms through the local transfer preview."""

import json
import socket
import statistics
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

from frametrace.pipeline_registry import Registry
from frametrace.pipeline_registry.guard import encoded
from frametrace.pipeline_registry.transfer import preview


def measure():
    samples = []
    with (
        TemporaryDirectory() as root,
        patch.object(
            socket, "socket", side_effect=AssertionError("network")
        ) as sockets,
    ):
        registry = Registry(root)
        for i in range(100):
            value = {"slot": i, "text": ""}
            remaining = 1024**2 - len(encoded(value))
            value["text"] = (
                ("数" * (remaining // 3) + "." * (remaining % 3))
                if i % 2
                else "x" * remaining
            )
            raw = encoded({"revision": 0, "catalog_revision": 0, "material": value})
            start = perf_counter_ns()
            result = preview(registry, "p", raw)
            samples.append(round((perf_counter_ns() - start) / 1e6, 3))
            if result["material_bytes"] != 1024**2 or result["sent"]:
                raise RuntimeError("Wrong preflight scope")
    return {
        "scope": "100 distinct 1 MiB material forms, alternating ASCII and Chinese, JSON parsing through diagnostic assembly, excluding HTTP",
        "count": len(samples),
        "sockets": sockets.call_count,
        "p50_ms": round(statistics.median(samples), 3),
        "p95_ms": sorted(samples)[94],
        "max_ms": max(samples),
        "samples_ms": samples,
    }


if __name__ == "__main__":
    report = measure()
    print(json.dumps(report, indent=2))
    if report["p95_ms"] > 300:
        raise SystemExit("P95 above 300 ms")
