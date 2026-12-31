"""Reproducible local probes, never contact a network or production workspace."""

import json
import socket
import statistics
import tempfile
from time import perf_counter_ns
from unittest.mock import patch

from . import Registry
from .guard import inspect_material


def measure(action):
    samples = []
    for i in range(100):
        start = perf_counter_ns()
        action(i)
        samples.append((perf_counter_ns() - start) / 1e6)
    return {
        "count": len(samples),
        "p50_ms": round(statistics.median(samples), 3),
        "p95_ms": round(sorted(samples)[94], 3),
        "max_ms": round(max(samples), 3),
    }


def run():
    with (
        tempfile.TemporaryDirectory() as path,
        patch.object(socket, "socket", side_effect=AssertionError("network")) as calls,
    ):
        reg = Registry(path)
        rows = [
            {
                "id": f"node_{i}",
                "label": "内网渲染",
                "address": f"http://10.0.0.1:18000/Worker{i}",
                "steps": ["render"],
                "protocol": "http" if i % 2 else "job",
                "model": "modelA",
                "version": "8.0",
                "zone": "lan",
                "auth_ref": "broker.node",
            }
            for i in range(500)
        ]
        reg.install(rows, revision=0)

        def reload(_):
            assert len(Registry(path).catalog()["endpoints"]) == 510

        payload = {"page": "数" * 349520}

        def inspect(_):
            inspect_material(payload)

        def original_case(i):
            key = f"p{i}"
            original = {
                "type": "review-only",
                "active": False,
                "external_cap": 0,
                "whole": False,
                "mode": "desktop" if i % 2 else "hybrid",
                "selection": {
                    "voice": "speech",
                    "render": "blender",
                    "still": "library",
                    "music": "off",
                },
            }
            return key, original

        def parse(i):
            key, original = original_case(i)
            assert reg.preview(key, {"import": original})["profile"] == original["mode"]

        def migrate(i):
            key, original = original_case(i)
            reg.save(key, {"revision": 0, "import": original})
            x = reg.export(key)
            reg.save(key, {"revision": 1, "import": x})
            assert x == reg.export(key)

        return {
            "reload": measure(reload),
            "inspect": measure(inspect),
            "parse": measure(parse),
            "migration": measure(migrate),
            "sockets": calls.call_count,
        }


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
