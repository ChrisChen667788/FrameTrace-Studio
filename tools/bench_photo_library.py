"""Local HTTP (ASGI) benchmark. Generates only synthetic PNGs, no model orders."""

import base64
import json
import math
import os
import platform
import random
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from frametrace.app import create_app
from frametrace.art_review.scene import PROVIDERS, as_png, digest, unbox


def frame(i, variant=0):
    image = Image.new("RGB", (96, 64), (i >> 8, i % 256, 80))
    draw = ImageDraw.Draw(image)
    draw.rectangle((10, 12, 72, 48), fill=(100, 165, 210))
    draw.ellipse((24, 19, 46, 41), fill=(14, 32, 58))
    if variant:
        draw.rectangle((72, 6, 89, 16), fill=(80 * variant, 80, 127))
    return "data:image/png;base64," + base64.b64encode(as_png(image)).decode("ascii")


def timings(records):
    return {
        "n": len(records),
        "median_ms": statistics.median(records),
        "p95_ms": sorted(records)[math.ceil(0.95 * len(records)) - 1],
        "max_ms": max(records),
        "samples_ms": records,
    }


def benchmark(client, out):
    project = client.get("/api/projects").raise_for_status().json()[0]
    prefix = "/api/director/{pid}/{v}/photos".format(**project)

    def post(path, data):
        return client.post(prefix + path, json=data).raise_for_status().json()

    expected = {}
    started = perf_counter()
    for offset in range(0, 10000, 100):
        photos = []
        for i in range(offset, offset + 100):
            key = f"cam_{i:04}"
            data = frame(i)
            expected[key] = digest(unbox(data)[1])
            photos.append({"id": key, "kind": "original", "image": data})
        report = post("/import", {"photos": photos})
        assert report["added"] == 100 and report["originals"] == offset + 100
    imports = perf_counter() - started
    assert len(set(expected.values())) == 10000
    rng = random.Random(91)
    keys = list(expected)
    hot = {}
    for size, runs in ((1, 100), (20, 200), (500, 40)):
        times = []
        for r in range(runs + 10):
            wanted = rng.sample(keys, size)
            start = perf_counter()
            report = post("/lookup", {"wanted": wanted})
            elapsed = (perf_counter() - start) * 1000
            assert (
                report["matched"] == {k: expected[k] for k in wanted}
                and not report["conflicts"]
            )
            if r >= 10:
                times.append(round(elapsed, 4))
        hot[str(size)] = timings(times)
    key = keys[0]
    original = {"id": key, "sha256": expected[key]}
    assert post("/original", original)["original"] == frame(0)
    cards = {k: frame(0, i) for i, k in enumerate(PROVIDERS, 1)}
    scene = original | {
        "prompt": "同一合成设备封面，仅比较右上色块",
        "camera": "固定正视",
        "constraints": "保留机体与轮廓",
        "protected": [[10, 12, 72, 48]],
        "images": cards,
    }
    review = post("/review", scene)
    assert review["status"] == "review" and not review["sent"]
    assert review["referenceSha256"] == expected[key]
    assert [c["id"] for c in review["cards"]] == list("ABC")
    (out / "original.png").write_bytes(unbox(frame(0))[1])
    for card in review["cards"]:
        (out / (card["id"] + ".png")).write_bytes(unbox(card["preview"])[1])
    (out / "anonymous.json").write_text(
        json.dumps(
            {
                "brief": {k: v for k, v in scene.items() if k != "images"},
                "review": review,
                "synthetic": True,
                "independent_ballot": None,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    # Attempt to relabel all three generated candidate images as originals.
    post(
        "/import",
        {
            "photos": [
                {"id": "fake" + k, "kind": "original", "image": v}
                for k, v in cards.items()
            ]
        },
    )
    quarantined = post("/lookup", {"wanted": ["fake" + k for k in cards]})
    assert not quarantined["matched"] and all(
        r["state"] == "concept" for r in quarantined["items"]
    )
    return {
        "scenario": "synthetic, in-process ASGI TestClient, SQLite on disk, 96x64 PNG",
        "system": platform.system(),
        "arch": platform.machine(),
        "python": platform.python_version(),
        "unique": len(expected),
        "create_and_import_s": imports,
        "warmup_per_size": 10,
        "hot_ms_by_query_size": hot,
        "quarantine": quarantined,
        "sent": False,
        "verified": False,
    }


def main():
    out = Path(sys.argv[1])
    out.mkdir(exist_ok=True, parents=True)
    os.environ["FT_DEMO_BUILDS"] = "manual"
    with (
        tempfile.TemporaryDirectory(dir=out) as folder,
        TestClient(
            create_app(Path(folder)), headers={"x-frametrace": "local"}
        ) as client,
    ):
        report = benchmark(client, out)
    (out / "benchmark.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(report["unique"], "images,", report["create_and_import_s"], "seconds")
    for size, timing in report["hot_ms_by_query_size"].items():
        print(size, "IDs, p95", timing["p95_ms"], "ms")
        assert timing["p95_ms"] <= 300


if __name__ == "__main__":
    main()
