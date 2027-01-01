"""Bind #61 screen-space curves to a real Blender subject, then reopen and measure."""

import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

from ..advisor.datafilm import check, integer, num, rows, text
from ..pipeline_registry.guard import digest
from ..power_review.common import fields
from .local import local_file, save, sha, stage
from .visual import camera, cubic


def bake(source, spec, output, blender="blender"):
    fields(spec, "plan subject_object anchor offsets resolution world")
    path = local_file(source)
    check(path.suffix.lower() == ".blend", "需要 .blend 原件")
    check(shutil.which(blender), "本机未找到 Blender")
    width, height = [integer(n, 16, 8192) for n in rows(spec["resolution"], 2, 2)]
    check(width * height <= 4096 * 2160, "画布过大")
    plan = spec["plan"]
    fps = Fraction(plan["fps"])
    check(
        sum(integer(s["frames"], 2, 12000) for s in rows(plan["shots"], 1, 40))
        <= 12000,
        "每批最多 12000 帧",
    )
    result = camera(plan)
    check(not result["issues"], "先修复机位、越轴或主体连续性")
    check(
        set(spec["offsets"]) == {cut["id"] for cut in result["cuts"]},
        "各镜须指定独立位置曲线",
    )
    data = {
        "object": text(spec["subject_object"], 63),
        "subject": plan["subject"],
        "world": [num(c, 0, 1) for c in rows(spec["world"], 3, 3)],
        "resolution": [width, height],
        "anchor": [num(c, -1e6, 1e6) for c in rows(spec["anchor"], 3, 3)],
        "fps": [round(fps), float(round(fps) / fps)],
        "sequence": [],
        "revision": result["revision"],
    }
    for cut in result["cuts"]:
        axes = list(
            zip(
                *[
                    [num(v, -1e6, 1e6) for v in rows(p, 3, 3)]
                    for p in rows(spec["offsets"][cut["id"]], 4, 4)
                ],
                strict=True,
            )
        )
        for i, (x, y, focal) in enumerate(cut["path"]):
            t = cubic(cut["curve"]["time"], i / (len(cut["path"]) - 1))
            point = [cubic(list(a), t) for a in axes]
            check(
                0 <= x < width
                and 0 <= y < height
                and sum(v * v for v in point) > 0.000001,
                "主体或机位超出范围",
            )
            data["sequence"].append(
                {
                    "id": cut["id"],
                    "frame": cut["start"] + i + 1,
                    "xy": [x, y],
                    "focal": focal,
                    "offset": point,
                }
            )
    pin = sha(path)
    data["revision"] = digest([pin, data])
    with stage(output) as tmp:
        save(tmp / "plan.json", data)
        script = Path(__file__).with_name("rig_worker.py").resolve()
        native = tmp / "project.blend"
        for action, project in (("bake", path), ("measure", native)):
            cmd = [
                blender,
                "--background",
                "--factory-startup",
                "--disable-autoexec",
                "--offline-mode",
                "-noaudio",
                str(project),
                "--python-exit-code",
                "3",
                "--python",
                str(script),
                "--",
                action,
                str(tmp),
            ]
            subprocess.run(
                cmd,
                check=True,
                timeout=900,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
        check(sha(path) == pin, "原件发生变化")
        result = json.loads((tmp / "measurements.json").read_bytes())
        check(len(result) == len(data["sequence"]), "漏测关键帧")
        worst = max(v["px"] for v in result)
        delta = max(abs(v["delta"]) for v in result)
        issues = [
            v["frame"]
            for v in result
            if v["px"] > 2
            or abs(v["delta"]) > 1
            or not v["in_frustum"]
            or v["occluder"]
            or v["silhouette"]["inconclusive"]
            or v["silhouette"]["covered"]
            or v["silhouette"]["outside"]
            or v["lens_error"] > 0.001
            or v["offset_error"] > 0.0001
        ]
        report = {
            "frames": len(result),
            "max_px": worst,
            "max_delta": delta,
            "silhouette": {
                "samples": "11x11",
                "covered_frames": [
                    v["frame"] for v in result if v["silhouette"]["covered"]
                ],
                "clipped_frames": [
                    v["frame"] for v in result if v["silhouette"]["outside"]
                ],
                "unresolved_frames": [
                    v["frame"] for v in result if v["silhouette"]["inconclusive"]
                ],
                "requires_material_review": True,
            },
            "issues": issues,
            "state": "blocked" if issues else "review",
            "subject": plan["subject"],
            "source": pin,
            "revision": data["revision"],
            "object": data["object"],
            "native": sha(native),
            "independent_acceptance": False,
        }
        save(tmp / "camera.json", report)
    return report
