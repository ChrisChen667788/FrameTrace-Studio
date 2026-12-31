"""Cross-import two isolated SQLite registries with 100 distinct synthetic fixtures."""

import json
import platform
import sqlite3
import statistics
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from frametrace.pipeline_registry import Registry
from frametrace.pipeline_registry.guard import encoded, read_json
from frametrace.pipeline_registry.migration import Sources, review
from frametrace.pipeline_registry.policy import SCHEMA, policy_defaults


def sample(i=0):
    rows = []
    for protocol, zone, host in [
        ("http", "machine", "http://127.0.0.1:80"),
        ("job", "lan", "http://10.1.2.3:18000"),
        ("sse", "external", "https://Node.Example.invalid:443"),
    ]:
        rows.append(
            {
                "id": f"{protocol}_{i}",
                "label": "渲染服务",
                "model": f"ModelA/{i}",
                "version": "V2",
                "protocol": protocol,
                "zone": zone,
                "address": f"{host}/Pipeline/{i}/Generate",
                "auth_ref": "broker.synthetic",
                "timeout_ms": (i + 1) * 1000,
                "steps": ["render"],
            }
        )
    for provider, model in [
        ("  ＣＯＤＥＸ   ＩＭＡＧＥ  ", "Codex_Image"),
        ("ＳＥＥＤＲＥＡＭ", "Seedream-5.0-Pro"),
        ("  ＭＩＮＩ  ＭＡＸ", "MINIMAX"),
    ]:
        rows.append(
            {
                **rows[1],
                "id": f"art_{i}_{len(rows)}",
                "label": "同题工作室",
                "provider": provider,
                "model": model,
                "steps": ["still"],
            }
        )
    selected = {
        "render": [rows[i % 3]["id"]],
        "still": [x["id"] for x in rows[3:]][::-1],
    }
    data = {
        "schema": SCHEMA,
        "project": {
            **policy_defaults(),
            "profile": "  ＨＹＢＲＩＤ ",
            "selections": selected,
        },
    }
    if i % 2:
        data = {
            "type": "review-only",
            "active": False,
            "external_cap": 0,
            "mode": "ＤＥＳＫＴＯＰ ",
            "selection": {
                "render": rows[i % 3]["id"],
                "still": "library",
                "music": "off",
            },
            "whole": False,
        }
    return Sources(
        json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8-sig"),
        encoded(rows),
        f"检查 ＧＰＵ {i}，额定 100.00 kW，路径 /CasePath\r\n".encode(),
    )


def installed_rows(registry):
    # Read the actual persisted payload, never reconstruct it from the preview.
    with closing(sqlite3.connect(registry.db)) as db:
        raw = db.execute(
            "SELECT config FROM registry_catalog WHERE revision=1"
        ).fetchone()[0]
    return encoded(read_json(raw)["custom"])


def measure():
    receipts = []
    originals = set()
    with TemporaryDirectory() as folder:
        for i in range(100):
            base = sample(i)
            aliases = encoded(
                [
                    {
                        "endpoint": f"job_{i}",
                        "version": "V2",
                        "name": f"Model A · {i}",
                        "aliases": [f"ModelA/{i}"],
                    }
                ]
            )
            src = Sources(base.project, base.endpoints, base.task, aliases)
            started = perf_counter_ns()
            inspection = review(src)
            parsed = perf_counter_ns()
            originals.add(inspection.report["source_sha256"]["project"])
            left = Registry(Path(folder) / f"source-{i}")
            right = Registry(Path(folder) / f"destination-{i}")
            setup = left.install(read_json(src.endpoints), revision=0)
            install = right.install(
                read_json(inspection.canonical_endpoints), revision=0
            )
            before = left.save(
                "demo", {"revision": 0, "import": read_json(src.project)}
            )
            after = right.save(
                "demo",
                {"revision": 0, "import": read_json(inspection.canonical_project)},
            )
            returned = right.export("demo")
            imported = left.save("demo", {"revision": 1, "import": returned})
            recheck = review(
                Sources(
                    encoded(returned), installed_rows(right), src.task, src.aliases
                ),
                against=installed_rows(left),
            )
            checks = {
                "source_bytes": inspection.original == src,
                "installed_digest": setup["digest"] == install["digest"],
                "catalog": recheck.report["catalog_comparison"]["equal"],
                "project": encoded(left.export("demo"))
                == encoded(returned)
                == inspection.canonical_project,
                "policy_fingerprint": before["fingerprint"] == after["fingerprint"],
                "resolved_steps": before["steps"]
                == after["steps"]
                == imported["steps"],
                "review_rows": recheck.report["rows"] == inspection.report["rows"],
                "stable_hashes": recheck.report["canonical_sha256"]
                == inspection.report["canonical_sha256"],
                "task_match": recheck.report["task_match"]
                == inspection.report["task_match"],
            }
            receipts.append(
                {
                    "case": i,
                    "source": inspection.report["source"],
                    "profile": inspection.report["profile"],
                    "parse_ms": round((parsed - started) / 1e6, 4),
                    "round_trip_ms": round((perf_counter_ns() - started) / 1e6, 4),
                    "differences": [k for k, v in checks.items() if not v],
                }
            )
    measurements = {}
    for key in ["parse_ms", "round_trip_ms"]:
        points = sorted(r[key] for r in receipts)
        measurements[key] = {
            "p50": statistics.median(points),
            "p95": points[94],
            "max": points[-1],
        }
    return {
        "python": platform.python_version(),
        "system": platform.system(),
        "machine": platform.machine(),
        "cases": len(receipts),
        "distinct_project_inputs": len(originals),
        "different": sum(bool(x["differences"]) for x in receipts),
        **measurements,
        "receipts": receipts,
    }


if __name__ == "__main__":
    events = []

    def stop(event, args):
        if event.startswith("socket.") or event in {"os.system", "subprocess.Popen"}:
            events.append(event)
            raise AssertionError("unexpected external operation")

    sys.addaudithook(stop)
    result = measure()
    result["unexpected_io"] = events
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if (
        events
        or result["different"]
        or result["distinct_project_inputs"] != 100
        or result["parse_ms"]["p95"] > 100
    ):
        raise SystemExit(1)
