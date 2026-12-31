"""Check every encoded frame against Blender and bind the evidence to a comparison."""

import argparse
import json
import math
import subprocess
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

from frametrace.assembly_direction import FPS, N, parse, poses
from tools.assemble_routed_film import probe
from tools.direct_scene import save
from tools.render_scene import _read, digest


def load(root, file):
    return json.loads(_read(root, file, 8 * 1024**2))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def match(path, h):
    require(
        not path.is_symlink() and path.is_file() and h == digest(path),
        "证据或素材不符 " + path.name,
    )


def validate(root):
    data = load(root, "assembly.json")
    check = load(root, "check.json")
    report = load(root, "quality.json")
    s = data["settings"]
    require(
        s == report["settings"] == load(root, "settings.json")
        and s["kind"] == report["step"]
        and s["source_sha256"] == report["hashes"]["source"],
        "装配信息不符",
    )
    require(
        data["frames"] == check["frames"] == N and data["fps"] == check["fps"] == FPS,
        "时基不符",
    )
    match(root / "assembly.json", check["manifest_sha256"])
    match(root / "scene.blend", check["blend_sha256"])
    require(
        check["blend_sha256"]
        == data["blend_sha256"]
        == report["hashes"]["scene.blend"],
        "复开记录不符",
    )
    match(root / "direction.json", report["hashes"]["direction.json"])
    plan = parse(_read(root, "direction.json", 16384).decode())
    expected = poses(s["kind"], plan, drive=s.get("drive", False))
    for actual, goal in zip(data["motion"], expected, strict=True):
        require(
            actual["frame"] == goal["frame"]
            and abs(actual["lens"] - goal["lens"]) < 1e-5
            and all(
                math.dist(actual[k], goal[k]) < 1e-5 for k in ("target", "position")
            ),
            "导演轨道偏移",
        )
    for key in ("start", "hero", "end"):
        match(root / (key + ".png"), report["stills"][key]["sha256"])
    return data, report, check


def same_shot(a, b):
    # Matched poses and motion isolate the treatment (including the set).
    require(
        not a["settings"]["reference"] and b["settings"]["reference"],
        "请按新版、原棚顺序提供目录",
    )
    for field in ("kind", "source_sha256", "width", "samples", "device", "drive"):
        require(
            a["settings"].get(field, False) == b["settings"].get(field, False),
            "对照条件不一致",
        )
    require(
        a["motion"] == b["motion"]
        and a["rig"] == b["rig"]
        and a["blender"] == b["blender"],
        "机位、机械绑定或渲染器版本不一致",
    )


def compare_encoded(root, video):
    dest = root / "film.mp4"
    require(
        (video["fps"], video["frames"], video["width"], video["height"])
        == (FPS, N, 1280, 720),
        "成片规格不符",
    )
    match(dest, video["sha256"])
    probe(dest, "装配成片", N, False)
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            dest,
            "-an",
            "-vf",
            "scale=160:90:flags=area:in_color_matrix=bt709,format=rgb24",
            "-frames:v",
            str(N),
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=240,
    )
    count = 160 * 90 * 3
    require(len(raw) == N * count and len(video["samples"]) == N, "帧数量不一致")
    errors = []
    for i, sample in enumerate(video["samples"]):
        file = root / "frames" / f"{i + 1:04d}.png"
        match(file, sample["sha256"])
        with Image.open(file, formats=["PNG"]) as image:
            src = image.resize((160, 90), Image.Resampling.BOX).convert("RGB")
        decoded = Image.frombytes("RGB", (160, 90), raw[i * count : (i + 1) * count])
        error = sum(ImageStat.Stat(ImageChops.difference(src, decoded)).mean) / 3
        require(error < 4.0, f"第 {i + 1} 帧与原渲染差异过大")
        errors.append(round(error, 5))
    return {
        "frames": N,
        "max_rgb_mae": max(errors),
        "mean_rgb_mae": round(sum(errors) / len(errors), 5),
        "rgb_mae_by_frame": errors,
    }


def verify(root, reference=None):
    doc, quality, check = validate(root)
    contacts = load(root, "contacts.json")
    require(
        contacts["source_blend_sha256"] == check["blend_sha256"]
        and contacts["clear_at_samples"] is True,
        "接触检查缺失或不符",
    )
    kind = doc["settings"]["kind"]
    require(
        contacts["comparison"]
        == {"turbine": "shaft_vs_fixed", "mill": "gear_pair"}[kind],
        "接触检查与机型不匹配",
    )
    if kind == "turbine":
        require(
            contacts["stationary_meshes"] > 0
            and contacts["blade_sweep_candidates"] == 0,
            "叶列扫掠范围需复核",
        )
    rows = contacts["samples"]
    require(
        len(rows) == 2 * N - 1
        and all(
            x["frame"] == i / 2 + 1 and x["overlapping_faces"] == 0
            for i, x in enumerate(rows)
        ),
        "抽查帧有遗漏或发现交叉",
    )
    if reference:
        prior, _, _ = validate(reference)
        same_shot(doc, prior)
    out = {
        "schema": "frametrace.assembly-check.v1",
        "source_sha256": doc["settings"]["source_sha256"],
        "scene_sha256": doc["blend_sha256"],
        "reference_sha256": prior["blend_sha256"] if reference else None,
        "frames": N,
        "contact_samples": len(rows),
        "contact_scope": contacts["comparison"],
        "camera": check["camera"],
        "rotors": check["rotors"],
    }
    if doc["settings"]["motion"]:
        out["video"] = compare_encoded(root, quality["video"])
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("--reference", type=Path)
    opts = p.parse_args()
    try:
        data = verify(**vars(opts))
        label = "comparison.json" if opts.reference else "verification.json"
        dest = opts.root / label
        if dest.exists():
            require(load(opts.root, label) == data, "上次核对结果不同，保留历史记录")
        else:
            save(dest, data)
        print("装配核对完成", data.get("video", {}).get("frames", 0), "帧影片")
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        p.exit(2, f"装配验证未完成 · {exc}\n")


if __name__ == "__main__":
    main()
