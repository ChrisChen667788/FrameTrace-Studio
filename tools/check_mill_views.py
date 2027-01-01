"""Operation 27. Recheck old assembly passes against native frame and still receipts."""

import argparse
import json
from pathlib import Path

from PIL import Image, ImageChops

from frametrace.cg_gate import unique
from frametrace.cg_render import checked_volume
from frametrace.fusion import CUTS, LENGTH, NAMES, moment, sha
from frametrace.fusion_qc import check
from frametrace.industrial_review.common import integer, items, need


def _file(root, relative, limit):
    p = root / relative
    need(
        p.resolve().is_relative_to(root.resolve())
        and not p.is_symlink()
        and p.is_file()
        and 0 < p.stat().st_size <= limit,
        "缺少项目内常规原件或文件超限",
    )
    return p


def _pixels(path):
    with Image.open(path) as img:
        need(
            img.format == "PNG" and 0 < img.width <= 4096 and 0 < img.height <= 2160,
            "仅支持不超过 4K 的 PNG",
        )
        red, green, blue = img.convert("RGB").split()
        bins = ImageChops.darker(ImageChops.darker(red, green), blue).histogram()
        return {
            "width": img.width,
            "height": img.height,
            "neutral_peak_fraction": sum(bins[250:]) / (img.width * img.height),
        }


def _stills(root, rows):
    ref = _file(root, "review/joint-finish.json", 4_000_000)
    digest = sha(ref)
    joint = json.loads(ref.read_bytes(), object_pairs_hook=unique)
    seen = set()
    out = []
    for view in items(joint["views"], 60):
        n = integer(view["frame"], 1, LENGTH)
        path = _file(root, view["image"], 32_000_000)
        need(
            path.resolve() not in seen
            and sha(path) == view["sha256"]
            and view["evidence"] == rows[n - 1],
            "定帧重复、摘要或帧号不匹配",
        )
        seen.add(path.resolve())
        data = _pixels(path)
        need(sha(path) == view["sha256"], "中途换图")
        out.append(
            {"frame": n, "shot": rows[n - 1]["view"], "sha256": view["sha256"], **data}
        )
    need(sha(ref) == digest, "定帧记录已变化")
    return out


def replay(root, *, first=False, stills=False):
    need(not first or not stills, "初版没有对应定帧清单")
    folder = root / "review/take1" if first else root / "review"
    need(folder.resolve().is_relative_to(root.resolve()), "目录越界")
    manifest = _file(folder, "fusion-qc.json", 4_000_000)
    depth = _file(folder, "depth-1-1440.jsonl", 64_000_000)
    geometry = _file(folder, "geometry.json", 4_000_000)
    pins = [sha(p) for p in (manifest, depth, geometry)]
    doc = json.loads(manifest.read_bytes(), object_pairs_hook=unique)
    need(
        pins[1:]
        == [doc["evidence"]["depth_sha256"], doc["evidence"]["geometry_sha256"]],
        "几何或深度指纹不符",
    )
    geometry_rows = items(
        json.loads(geometry.read_bytes(), object_pairs_hook=unique), LENGTH, LENGTH
    )
    # Evaluate per-shot to keep raw distance arrays bounded, including on long films.
    shots = []
    records = []
    with depth.open("rb") as stream:
        for begin in CUTS:
            rows = []
            for n in range(begin, begin + 240):
                g = geometry_rows[n - 1]
                line = stream.readline(128000)
                need(line and len(line) < 128000, "深度缺帧或超限")
                d = json.loads(line, object_pairs_hook=unique)
                shot, _, tick = moment(n)
                need(
                    g["frame"] == n and d["frame"] == n and g["view"] == NAMES[shot],
                    "几何或深度帧号错位",
                )
                need(
                    set(d) == {"frame", "total", "visible", "projected", "depth_m"}
                    and len(d["depth_m"]) <= 2304
                    and d["total"] == (13 if tick is None else 54),
                    "测点或跟踪主体不符",
                )
                rows.append(
                    {
                        **g,
                        **d,
                        "frame": len(rows) + 1,
                        "subject_set": "assembly_anchors"
                        if tick is None
                        else "particles",
                    }
                )
            sub = check(rows, [1])
            for i, record in enumerate(sub["samples"], begin):
                record["frame"] = i
                records.append(record)
            data = sub["samples"]
            shots.append(
                {
                    "view": data[0]["view"],
                    "start": begin,
                    "depth_samples": sum(x["depth_samples"] for x in data),
                    "blocked": [
                        begin + c["frame"] - 1
                        for c in sub["issues"]
                        if c["level"] == "block"
                    ],
                    "partial_frames": sum(
                        0 < x["visible"] < x["projected"] for x in data
                    ),
                    "fully_hidden": [
                        x["frame"] for x in data if x["projected"] and x["visible"] == 0
                    ],
                    "half_or_less": sum(
                        0 < x["visible"] <= x["projected"] / 2 for x in data
                    ),
                    "min_visible_fraction": min(
                        x["visible"] / x["projected"] if x["projected"] else 0
                        for x in data
                    ),
                }
            )
        need(not stream.read(1), "深度记录包含多余帧")
    need(
        records == doc["samples"] and doc["cuts"] == list(CUTS), "与既有几何复核不一致"
    )
    images = _stills(root, records) if stills else []
    need(pins == [sha(p) for p in (manifest, depth, geometry)], "复核期间原件变化")
    return {
        "operation": 27,
        "source_sha256": pins,
        "shots": shots,
        "stills": images,
        "status": "blocked" if any(s["blocked"] for s in shots) else "review",
        "independent_acceptance": False,
        "ue_started": False,
        "object_id_verified": False,
        "scope": "六镜头 Metal 首命中距离与投影计数。高亮统计为定帧中性白占比，无法归因于反射。缺逐像素对象 ID 和高光分层，不能替代八机位专项验收。",
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--first", action="store_true")
    p.add_argument("--stills", action="store_true")
    args = p.parse_args()
    base = checked_volume()
    if (
        not base
        or args.out.resolve() != args.out
        or base / "projects" not in args.out.parents
    ):
        p.error("请使用工作盘项目内的新文件")
    result = replay(args.root, first=args.first, stills=args.stills)
    with args.out.open("x") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(
        result["status"],
        len(result["stills"]),
        sum(len(s["fully_hidden"]) for s in result["shots"]),
    )
    return 2 if result["status"] == "blocked" else 0


if __name__ == "__main__":
    raise SystemExit(main())
