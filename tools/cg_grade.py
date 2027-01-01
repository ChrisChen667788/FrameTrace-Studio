"""Check native linear frames or create a new, non-destructive OCIO proof."""

import argparse
import json
from pathlib import Path

from frametrace.cg_negative import (
    DISPLAYS,
    LOOKS,
    budget,
    check_sequence,
    hash_pixels,
    open_linear,
    proof_strip,
    scopes,
)
from frametrace.cg_render import checked_volume, digest, read, write
from frametrace.fusion import NAMES, moment, sha


def verify(folder):
    job = read(folder / "native/input.json")
    if digest({k: v for k, v in job.items() if k != "id"}) != job["id"]:
        raise ValueError("原始任务已改变")
    archive = folder / "archive"
    index = check_sequence(archive, job["first"], job["last"], job["id"])
    if index != read(archive / "index.json"):
        raise ValueError("序列回读不一致")
    rows = read(archive / "records.json")
    values = []
    for row, ref in zip(rows, index["frames"], strict=True):
        frame = ref["n"]
        path = folder / "native" / f"{frame:04}.exr"
        src = read(path.with_suffix(".json"))
        raw, h = open_linear(path, tagged=False)
        tagged, meta = open_linear(archive / path.name)
        if not (
            ref["hash"] == row["sha256"]
            and src["native"] == sha(path) == row["native"]
            and h.get("colorInteropID") == "lin_rec709_scene"
            and src["job"] == job["id"] == row["source"]
            and src["frame"] == frame == row["frame"] == int(h["Frame"])
            and src["camera"] == NAMES[moment(frame)[0]] == h["Camera"].split()[-1]
            and src["samples"] == job["samples"] == int(h["cycles.ViewLayer.samples"])
            and src["device"] == "CPU"
            and src["engine"] == "CYCLES"
            and row["bytes"] == (archive / path.name).stat().st_size
            and row["size"] == list(tagged.shape)
            and raw.shape == tagged.shape == (job["height"], job["width"], 4)
            and hash_pixels(raw) == row["pixel"] == meta["ftPixels"]
        ):
            raise ValueError("底片与归档不一致")
        values.append(scopes(raw))
    return {
        "sequence": index,
        "native": rows,
        "samples": job["samples"],
        "denoise": job.get("denoise"),
        "scopes": values,
        "signed_off": False,
    }


def report(folders, dest):
    evidence = [verify(p) for p in folders]
    peaks = [max(x["rgb_max"]) for e in evidence for x in e["scopes"]]
    stats = {
        "原生与归档逐值相同": f"{len(peaks)} / {len(peaks)} 帧次",
        "最高线性分量": f"{max(peaks):.3f}",
        "底片格式": "32 位 RGBA · ZIP",
        "全片单份预留": f"{budget(3840, 2160, 1440, 0)['required_free_bytes'] / 1e9:.1f} GB",
    }
    for i, x in enumerate(evidence):
        seq = x["sequence"]
        h, w, _ = seq["shape"]
        stats[f"试验 {i + 1}"] = (
            f"{w}×{h} · {x['samples']} spp · F{seq['first']}–{seq['last']}"
        )
    doc = {
        "title": "场景线性底片",
        "metrics": stats,
        "trials": evidence,
        "signed_off": False,
        "pending": [
            "全片仍为有损中间片，需独立输出 4K EXR",
            "标准监视器、调色师与交付色域复核",
        ],
    }
    write(dest / "summary.json", doc)
    return stats


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(required=True, dest="action")
    v = sub.add_parser("verify")
    v.add_argument("inputs", nargs="+", type=Path)
    l = sub.add_parser("look")
    l.add_argument("source", type=Path)
    l.add_argument("--config", required=True, type=Path)
    l.add_argument("--display", choices=sorted(DISPLAYS), default="sRGB")
    l.add_argument("--view", choices=sorted(LOOKS), default="AgX")
    l.add_argument("--gains", type=float, nargs=3, default=[1, 1, 1])
    for k, d in [("ev", 0), ("contrast", 1), ("saturation", 1)]:
        l.add_argument("--" + k, type=float, default=d)
    for cmd in (v, l):
        cmd.add_argument("--dest", required=True, type=Path)
    a = p.parse_args()
    root = checked_volume()
    if root and root / "projects" not in a.dest.resolve().parents:
        p.error("请在工作盘项目内输出")
    if a.action == "verify":
        result = report(a.inputs, a.dest)
    else:
        controls = {k: getattr(a, k) for k in ["gains", "ev", "contrast", "saturation"]}
        result = proof_strip(a.source, a.config, a.dest, controls, a.display, a.view)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
