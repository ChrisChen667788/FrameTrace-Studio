"""Read-only CPU inspection of assembled cuts against pinned independent trial frames."""

import argparse
import json
import math
import re
import subprocess
from pathlib import Path

from PIL import Image

from frametrace.cg_delivery_next_io import destination, outside
from frametrace.cg_field import require
from frametrace.cg_gate import load_strict
from frametrace.cg_phase_assembly import read
from frametrace.cg_proof import check_packets, plan_for, prefix
from frametrace.cg_render import RESERVE, checked_volume, digest, write
from frametrace.fusion import LENGTH, moment, sha, shutter_for
from tools.cg_director_qc import thumbnail, trials


def bind(row, record, trial):
    f = row["frame"]
    require(
        f == record["frame"] == trial["frame"]
        and row["view"] == record["camera"] == trial["camera"],
        "相机表错位",
    )
    for a, b in [("lens", "lens_mm"), ("fstop", "fstop"), ("distance", "focus_m")]:
        require(math.isclose(row[a], record[b], abs_tol=1e-4), "镜头参数与原件不同")
    require(
        math.isclose(shutter_for(f), record["shutter"], abs_tol=1e-5), "快门参数有变化"
    )
    require(
        abs(trial["a"]["ctrl"]["ev"] - record["exposure"]) < 0.0001,
        "曝光与参考变换不符",
    )
    require(record["engine"] == "CYCLES" and record["spp_limit"] >= 32, "采样上限不足")


def segment_map(clips):
    selected = {}
    for name, pin in clips:
        m = re.fullmatch(r"(\d{4})-(\d{4})\.mp4", name)
        require(m and re.fullmatch("[a-f0-9]{64}", pin), "段名或指纹无效")
        a, b = map(int, m.groups())
        require(0 <= b - a < 24 and moment(a)[0] == moment(b)[0], "段越过切点")
        for f in range(a, b + 1):
            require(f not in selected, "片段重叠")
            selected[f] = (name, pin, f - a, b - a + 1)
    return selected


def frame(queue, clip, roi=None, *, hd=False):
    import numpy as np

    name, pin, index, count = clip
    path = queue / name
    require(
        not path.is_symlink() and sha(path) == pin and 0 <= index < count,
        "片源变化或索引无效",
    )
    common = [
        "-v",
        "error",
        "-threads",
        "1",
        "-protocol_whitelist",
        "file",
        "-f",
        "mov",
        "-i",
        str(path),
    ]

    def call(cmd):
        return subprocess.run(
            cmd, check=True, stdout=subprocess.PIPE, timeout=90
        ).stdout

    if roi is None:
        check_packets(
            json.loads(
                call(
                    [
                        "ffprobe",
                        *common,
                        "-select_streams",
                        "v",
                        "-show_entries",
                        "packet=pts_time,duration_time:stream=width,height,pix_fmt,color_space,r_frame_rate",
                        "-of",
                        "json",
                    ]
                )
            ),
            count,
        )
        w, h = (1280, 720) if hd else (320, 180)
        filters = f"scale={w}:{h}:flags=area:in_color_matrix=bt709"
    else:
        x, y, w, h = roi
        require(
            all(type(v) is int for v in roi)
            and 0 <= x < x + w <= 3840
            and 0 <= y < y + h <= 2160,
            "原生画幅越界",
        )
        filters = f"crop={w}:{h}:{x}:{y},scale=iw:ih:in_color_matrix=bt709"
    raw = call(
        [
            "ffmpeg",
            "-nostdin",
            "-xerror",
            "-filter_threads",
            "1",
            *common,
            "-an",
            "-vf",
            f"select=eq(n\\,{index})," + filters,
            "-frames:v",
            "1",
            "-threads",
            "1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ]
    )
    require(len(raw) == w * h * 3 and sha(path) == pin, "回读期间片段改变")
    return np.frombuffer(raw, dtype="u1").reshape(h, w, 3)


def native_box(center):
    x, y = center
    require(type(x) is type(y) is int and 0 <= x < 320 and 0 <= y < 180, "定位越界")
    return [
        max(0, min(3456, x * 12 + 6 - 192)),
        max(0, min(1944, y * 12 + 6 - 108)),
        384,
        216,
    ]


def match_reference(data, cfg):
    require(
        data["job"] == cfg["job"] and data["samples"] >= 16 and data["denoise"] is True,
        "独立参考不匹配",
    )
    transforms = {r["a"]["transform"]["config_sha256"] for r in data["frames"]}
    require(len(transforms) == 1, "混用显示配置")
    return next(iter(transforms))


def eligible(pair, logs, table, examples):
    require(
        len(pair) == 2
        and pair[1] == pair[0] + 1
        and moment(pair[0])[0] == moment(pair[1])[0],
        "需要同一机位内的连续两帧",
    )
    states = []
    for f in pair:
        bind(table[f - 1], logs[f], examples[f])
        states.append(
            [examples[f]["a"]["ctrl"], examples[f]["a"]["transform"]["processor"]]
        )
    require(states[0] == states[1], "参考切点两侧色彩控制不一致")
    return all(not table[f - 1]["cut"] for f in pair)


def record_pair(
    queue, project, proof, stage, counts, table, logs, clips, examples, pair
):
    import numpy as np

    from frametrace.cg_finishing_stage import surface
    from frametrace.cg_finishing_stage_qc import decision, diagnose

    a, b = pair
    if not eligible(pair, logs, table, examples):
        return {"pair": pair, "state": "deferred", "reason": "dynamic_cutaway"}
    original = [frame(queue, clips[f]) for f in pair]
    cold = [thumbnail(proof, examples[f], "a") for f in pair]
    poses = [table[f - 1] for f in pair]
    layers = [surface(project, counts, p, (180, 320)) for p in poses]
    report, heat, warp = diagnose(poses, layers, original, cold)
    report.update(
        state=decision(report),
        images={},
        clips=[clips[f][1] for f in pair],
        shutters=[logs[f]["shutter"] for f in pair],
    )

    def store(key, rgb):
        path = stage / f"{a}-{key}.png"
        Image.fromarray(rgb).save(path)
        report["images"][key] = [path.name, sha(path)]

    for k, rgb in zip(
        ["previous", "current", "warped", "heat", "cold_a", "cold_b"],
        [*original, warp, heat, *cold],
        strict=True,
    ):
        # Keep the numerical comparison on the reference grid, and decode
        # separate 720p monitoring plates directly from the production clips.
        if k in ("previous", "current"):
            rgb = frame(queue, clips[a if k == "previous" else b], hd=True)
        store(k, rgb)
    if report["patches"]:
        roi = native_box(report["patches"][0]["center"])
        first, last = (frame(queue, clips[f], roi) for f in pair)
        store("crop_a", first)
        store("crop_b", last)
        report["crop"] = {
            "roi": roi,
            "screen_rgb_delta": (last.astype("f4") - first).mean(axis=(0, 1)).tolist(),
            "screen_mae": float(np.abs(last.astype("f4") - first).mean()),
        }
    return report


def inspect(queue, project, proof, pin, dest, end=None):
    from frametrace.cg_finishing_stage import mesh_table
    from frametrace.cg_finishing_stage_qc import cost, plan, windows

    outside(dest, queue, project, proof)
    cfg = plan_for(queue, project)
    records, files = prefix(queue, cfg, end)
    logs = {r["frame"]: r for r in records}
    root = project / "work/preview"
    table = read(root / "frames.json")
    require(len(table) == LENGTH, "帧表不完整")
    counts, pins = mesh_table(root)
    data, examples, _ = trials(proof, pin)
    config = match_reference(data, cfg)
    clips = segment_map(files)
    layout = windows(len(records))
    rows = []
    with destination(dest, RESERVE + 128 * 1024**2) as stage:
        for item in layout:
            for pair, ready in zip(
                [item["before"], item["after"]], item["ready"], strict=True
            ):
                if ready:
                    rows.append(
                        record_pair(
                            queue,
                            root,
                            proof,
                            stage,
                            counts,
                            table,
                            logs,
                            clips,
                            examples,
                            pair,
                        )
                    )
        work = plan([r for r in rows if r["state"] != "deferred"])
        require(
            (counts, pins) == mesh_table(root)
            and plan_for(queue, project) == cfg
            and sha(proof / "proof.json") == pin
            and prefix(queue, cfg, len(records)) == (records, files),
            "复核期间来源变化",
        )
        summary = {
            "schema": "ft.surface.1",
            "job": cfg["job"],
            "geometry": pins,
            "triangles": sum(counts.values()),
            "reference": pin,
            "display": config,
            "prefix": len(records),
            "windows": layout,
            "observations": rows,
            "work": work,
            "budget": cost(work, logs),
            "signed_off": False,
            "replaced": False,
        }
        write(stage / "inspection.json", summary)
        return digest(summary)


def verify(folder, pin):
    data = load_strict(folder / "inspection.json")
    require(
        digest(data) == pin
        and data["schema"] == "ft.surface.1"
        and data["signed_off"] is data["replaced"] is False,
        "回执摘要异常",
    )
    names = {"inspection.json"}
    for row in data["observations"]:
        for key, (name, hash_) in row.get("images", {}).items():
            require(
                re.fullmatch("[a-z_]+", key)
                and name == str(row["pair"][0]) + "-" + key + ".png"
                and name not in names,
                "异常帧名",
            )
            path = folder / name
            require(
                not path.is_symlink() and path.is_file() and sha(path) == hash_,
                "核对画面与报告不符",
            )
            names.add(name)
    require({p.name for p in folder.iterdir()} == names, "额外文件")
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    check = sub.add_parser("verify")
    check.add_argument("folder", type=Path)
    check.add_argument("--pin", required=True)
    scan = sub.add_parser("inspect")
    for key in ("queue", "project", "proof", "dest"):
        scan.add_argument(key, type=Path)
    scan.add_argument("--pin", required=True)
    scan.add_argument("--end", type=int)
    a = p.parse_args()
    root = checked_volume()
    if a.cmd == "verify":
        info = verify(a.folder, a.pin)
        print(json.dumps(info["budget"]))
        return
    require(
        a.dest.resolve() == a.dest
        and (not root or root / "projects" in a.dest.parents),
        "需要外盘新目录",
    )
    print(inspect(a.queue, a.project, a.proof, a.pin, a.dest, a.end))


if __name__ == "__main__":
    main()
