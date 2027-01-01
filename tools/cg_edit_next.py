"""Private, file-only cut list tool. Run with python -m tools.cg_edit_next."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from frametrace.advisor.cases_core import need
from frametrace.cg_edit_next import Index, signature, token
from frametrace.cg_edit_next_delivery import bundle, production, reopen
from frametrace.cg_edit_next_mix import diff
from frametrace.cg_render import checked_volume


def benchmark(n=10000, seeks=50000):
    p = {
        "fps": "30000/1001",
        "assets": {
            "video": {"frames": n * 120, "fps": "30000/1001", "sha256": "0" * 64}
        },
        "clips": [
            {
                "id": f"v{i}",
                "asset": "video",
                "track": "V1",
                "start": i * 120,
                "stop": (i + 1) * 120,
                "speed": 1,
                "src": i * 120,
            }
            for i in range(n)
        ],
        "locks": [],
    }
    started = perf_counter()
    idx = Index(p)
    built = perf_counter()
    latencies = []
    for i in range(seeks):
        t = (i * 65537) % (n * 120)
        at = perf_counter()
        hit = next(idx.span("V1", t, t + 1))
        latencies.append((perf_counter() - at) * 1e6)
        need(hit["start"] == t - t % 120, "检索错位")
    done = perf_counter()
    latencies.sort()
    need(n >= 6, "基准需至少六镜")
    k1, k2 = n // 3, 2 * n // 3
    expected = {"V1": [[120 * i, 120 * (i + 1)] for i in (k1, k2)]}
    revision = signature(p)
    preview_times = []
    for j in range(2000):
        # Vary both deltas on every drag; do not re-time an already cached answer.
        dx, dy = 1 + j % 23, -1 - j % 17
        ops = [
            {"op": "slip", "id": f"v{k1}", "delta": dx},
            {"op": "slip", "id": f"v{k2}", "delta": dy},
        ]
        at = perf_counter()
        preview = idx.preview_slips(ops, revision)
        preview_times.append((perf_counter() - at) * 1e6)
        need(
            preview["changed"] == expected
            and preview["sources"]
            == {f"v{k1}": str(k1 * 120 + dx), f"v{k2}": str(k2 * 120 + dy)},
            "预览与实际移源不一致",
        )
    preview_times.sort()
    original = [
        {"op": "slip", "id": f"v{k1}", "delta": 3},
        {"op": "slip", "id": f"v{k2}", "delta": -4},
    ]
    preview = idx.preview_slips(original, revision)
    t0 = perf_counter()
    q = idx.commit_slips(p, preview)
    t1 = perf_counter()
    changed = diff(p, q)
    t2 = perf_counter()
    need(
        changed == expected == preview["changed"],
        "重排影响范围异常",
    )
    return {
        "preview_count": len(preview_times),
        "preview_median_us": preview_times[len(preview_times) // 2],
        "preview_p99_us": preview_times[int(len(preview_times) * 0.99)],
        "edit_seconds": t1 - t0,
        "diff_seconds": t2 - t1,
        "dirty_frames": 240,
        "dirty_ranges": changed,
        "clips": n,
        "frames": 120 * n,
        "seeks": seeks,
        "build_seconds": built - started,
        "seek_seconds": done - built,
        "median_us": latencies[seeks // 2],
        "p99_us": latencies[int(seeks * 0.99)],
        "scope": "single process in-memory indexing and two-clip edit, no media decoding",
    }


def _read(path, limit):
    need(
        path.resolve() == path and path.is_file() and path.stat().st_size <= limit,
        "输入缺失、路径不规范或文件超限",
    )
    return path.read_bytes()


def _json(path):
    return json.loads(_read(path, 64 * 1024**2))


def _voices(folder, keys):
    out = {}
    for key in set(keys):
        need(
            key.startswith("voice") and key[5:].isascii() and key[5:].isdigit(),
            "只接受原始编号句轨",
        )
        out[key] = _read(folder / (key[5:] + ".wav"), 3000000)
    return out


def _pack(path, expected):
    manifest = _json(path / "manifest.json")
    need(type(manifest) is dict and len(manifest) <= 16, "交接清单异常")
    need(
        {x.name for x in path.iterdir()} == set(manifest) | {"manifest.json"},
        "交接目录内容不匹配",
    )
    files = {token(k): _read(path / k, 96 * 1024**2) for k in manifest}
    return reopen(files, manifest, expected)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    source = commands.add_parser("source")
    source.add_argument("frames", type=Path)
    source.add_argument("voices", type=Path)
    edit = commands.add_parser("edit")
    edit.add_argument("timeline", type=Path)
    edit.add_argument("recipe", type=Path)
    edit.add_argument("--voices", type=Path)
    bench = commands.add_parser("bench")
    for cmd in (source, edit, bench):
        cmd.add_argument("out", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("folder", type=Path)
    verify.add_argument("digest")
    args = parser.parse_args(argv)
    root = checked_volume()
    need(root is not None, "请先绑定外盘")
    if args.cmd == "verify":
        project = _pack(args.folder, args.digest)
        print(json.dumps({"revision": signature(project), "signed_off": False}))
        return
    out = args.out
    need(
        out.resolve() == out
        and root / "projects" in out.parents
        and out.parent.stat().st_dev == root.stat().st_dev
        and not out.exists(),
        "输出必须是已验证外盘 projects 下的新目录",
    )
    if args.cmd == "bench":
        result = benchmark()
        out.mkdir(mode=0o700)
        (out / "benchmark.json").write_text(json.dumps(result))
        print(json.dumps(result))
        return
    if args.cmd == "source":
        meta = _json(args.voices / "edit.json")
        voices = _voices(args.voices, [f"voice{x['id']:02d}" for x in meta["rows"]])
        p = production(
            _read(args.frames, 128 * 1024**2),
            meta,
            voices,
            _read(args.voices / "voice.wav", 60 * 1024**2),
        )
        recipe = {"base": signature(p), "operations": []}
    else:
        p = _json(args.timeline)
        recipe = _json(args.recipe)
        voices = (
            _voices(args.voices, [x["asset"] for x in p["clips"] if x["track"] == "A1"])
            if args.voices
            else None
        )
    files, manifest = bundle(p, recipe, voices)
    out.mkdir(mode=0o700)
    for name, raw in files.items():
        with (out / name).open("xb") as f:
            f.write(raw)
    digest = signature(manifest)
    (out / "manifest.json").write_text(json.dumps(manifest, sort_keys=True))
    check = _pack(out, digest)
    print(
        json.dumps(
            {
                "revision": signature(check),
                "manifest": digest,
                "files": len(files),
                "dirty_frames": json.loads(files["report.json"])["dirty_frames"],
                "signed_off": False,
            }
        )
    )


if __name__ == "__main__":
    main()
