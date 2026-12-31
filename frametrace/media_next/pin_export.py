"""Bridge complete CFR inspections into the specialist reviewer's frame index."""

import json
from fractions import Fraction
from itertools import islice

LABELS = {
    "black": "黑场",
    "freeze": "重复帧",
    "near_freeze": "近似冻结",
    "occlusion": "保护区变化",
}
PAGE_SIZE = 128


def export_pins(folder, report):
    video = report["video"]
    if not video["coverage_complete"] or not video["flagged_frames"]:
        return []
    spec = report["contract"]["video"]
    rate = Fraction(str(spec["fps"]))
    source = report["source_sha256"]
    windows = {s["start"]: s for s in video["shots"]}
    paths = []
    with (folder / "runs.jsonl").open(encoding="utf8") as stream:
        while spans := list(islice(stream, PAGE_SIZE)):
            markers = []
            steps = {}
            for line in spans:
                run = json.loads(line)
                window = windows[run["shot_start"]]
                step = "F" + str(window["start"])
                steps[step] = {
                    "id": step,
                    "start": window["start"],
                    "end": window["end"],
                    "source": "逐帧质检 · " + source[:12],
                }
                first, last = run["start"], run["end"] - 1
                label = LABELS[run["issue"]]
                for frame in sorted({first, last}):
                    markers.append(
                        {
                            "id": "M" + str(len(markers) + 1),
                            "frame": frame,
                            "step": step,
                            "note": f"{label} · F{first}–F{last} · 共 {last - first + 1} 帧",
                        }
                    )
            page = len(paths) + 1
            name = f"review-95-{page:04d}.json"
            data = {
                "session": f"逐帧复核 {page}",
                "fps_num": rate.numerator,
                "fps_den": rate.denominator,
                "media_binding": {"sha256": source, "frames": spec["frames"]},
                "steps": list(steps.values()),
                "annotations": markers,
            }
            (folder / name).write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            paths.append(name)
    return paths
