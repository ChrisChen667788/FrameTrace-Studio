"""Bind real image review receipts to corresponding geometry, without overriding human review."""

import argparse
import json
from pathlib import Path

from frametrace.cinema_vision import review
from frametrace.fusion import LENGTH, sha

# 1-based movie frames (FFmpeg n starts at zero). Ordering is part of each receipt.
STILLS = (59, 256, 365, 595, 745, 910, 946, 1085, 1243, 1412)
GROUPS = (
    ("ext", "drum", (1, 2, 3, 9, 10)),
    ("int", "wet", (4, 5, 6, 7, 8)),
    ("hall", "drum", (122, 391, 1330)),
    ("cycles", "wet", (626, 919, 1092)),
    ("variant", "wet", (626, 919, 1092)),
)


def combine(root, with_finish=False):
    evidence = root / "review"
    qc = json.loads((evidence / "fusion-qc.json").read_bytes())
    samples = qc["samples"]
    if len(samples) != LENGTH or any(s["frame"] != i for i, s in enumerate(samples, 1)):
        raise ValueError("missing geometry frames")
    if qc["evidence"]["geometry_sha256"] != sha(evidence / "geometry.json") or qc[
        "evidence"
    ]["depth_sha256"] != sha(evidence / "depth-1-1440.jsonl"):
        raise ValueError("geometry/depth receipt mismatch")
    if (
        with_finish
        and sha(root / "finish/review/geometry.json")
        != qc["evidence"]["geometry_sha256"]
    ):
        raise ValueError("variant changed the tracked positions")
    output = []
    for group, shot, indices in GROUPS:
        if group == "variant" and not with_finish:
            continue
        movie = group in {"ext", "int"}
        frames = [STILLS[i - 1] for i in indices] if movie else list(indices)
        dest = root / "finish" if group == "variant" else root
        paths = [
            evidence / f"picture/{i:02d}.png"
            if movie
            else dest / f"work/cycles/1280-{i:04d}.png"
            for i in indices
        ]
        path = evidence / f"vlm-{group}.json"
        source = json.loads(path.read_bytes())
        if source["receipt"]["mode"] != "ollama":
            raise ValueError("missing model receipt")
        validated = review(shot, paths, replay=path)
        for f, frame, p in zip(frames, validated["frames"], paths, strict=True):
            output.append(
                {
                    "frame": f,
                    "group": group,
                    "image": p.relative_to(root).as_posix(),
                    "sha256": frame["sha256"],
                    "model": source["receipt"]["model"],
                    "flags": frame["boxes"],
                    "evidence": samples[f - 1],
                    "depth_source": "Metal, same camera and frame. Not a Cycles Z pass.",
                }
            )
    return {
        "model_calls_recorded": len(output),
        "geometry_gate": qc["status"],
        "human_review": True,
        "signed_off": False,
        "needs_inspection": [(a["group"], a["frame"]) for a in output if a["flags"]],
        "views": output,
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", type=Path)
    p.add_argument("--finish", action="store_true")
    a = p.parse_args()
    report = combine(a.project, a.finish)
    with (
        a.project / "review" / ("joint-finish.json" if a.finish else "joint.json")
    ).open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
    print(
        report["geometry_gate"],
        report["model_calls_recorded"],
        len(report["needs_inspection"]),
    )
