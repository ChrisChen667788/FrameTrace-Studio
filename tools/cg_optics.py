"""Fit local camera priors, appearance signals, correspondence and optional chessboard calibration."""

import argparse
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from frametrace.cg_field import code, digest, fields, require, sources
from frametrace.cg_optics import bounds, cpu, extract, photo, trace_pitch
from frametrace.cg_optics_geometry import board_points, calibrate, optics_grid, pair
from frametrace.storage_profile import storage_root

SCHEMA = "frametrace.optics/1"


def _strict(pairs):
    d = dict(pairs)
    require(len(pairs) == len(d), "重复字段")
    return d


def _summary(report):
    pairs = report["pairs"]
    cameras = list(report["images"].values())
    scopes = sorted({round(i["camera"]["focal_mm"], 2) for i in cameras})
    cal = report["chessboard"]
    metrics = {
        "核对原片": f"{len(cameras)} 张",
        "镜头标称": " / ".join(f"{n:g}" for n in scopes) + " mm",
        "外观取样": f"{len(report['patches'])} 处",
        "双向匹配": f"{sum(p['plane']['matches'] for p in pairs.values())} 对",
        "可用视差": f"{sum(p['pose']['eligible'] for p in pairs.values())} / {len(pairs)} 组",
        "平面复核超差": f"{sum(p['plane']['review_required'] for p in pairs.values())} 组",
        "镜头内参": "标定板留出通过，待核"
        if cal and cal["within_limit"]
        else "仅 EXIF 初值",
    }
    if (
        len({tuple(img["camera"]["display_size"]) for img in cameras}) == 1
        and len(scopes) == 1
    ):
        metrics["首张水平视角估计"] = f"{cameras[0]['camera']['fov_deg'][0]:.2f}°"
    return {
        "title": "设备实拍与镜头核查",
        "metrics": metrics,
        "pending": [
            "同一设备静止多视角、可追溯尺度与独立测点",
            "同焦距棋盘原件、镜头畸变及人工复核",
            "色卡、偏振反照率、磨损与粗糙度实测",
        ],
        "signed_off": False,
    }


def _maps(out, verify, name, maps):
    _, np = cpu()
    target = out / (name + ".npz")
    require(not target.is_symlink(), "不能使用外部图层链接")
    if verify:
        require(
            target.is_file() and target.stat().st_size < 64 * 1024**2,
            "图层包缺失或异常",
        )
        with np.load(target, allow_pickle=False) as old:
            require(
                set(old.files) == set(maps)
                and all(np.array_equal(old[k], v) for k, v in maps.items()),
                "图层内容已变化",
            )
    else:
        with target.open("xb") as f:
            np.savez_compressed(f, **maps)
    return digest(target)


def inspect(plan, out, verify=False):
    cv, np = cpu()
    root = storage_root()
    require(
        out.absolute() == out.resolve()
        and (not root or root / "projects" in out.resolve().parents),
        "需要工作盘项目目录",
    )
    require(
        plan.stat().st_size < 1048576 and not plan.is_symlink(),
        "计划文件过大或不是原件",
    )
    raw = plan.read_bytes()
    spec = json.loads(raw, object_pairs_hook=_strict)
    if "chessboard" not in spec:
        spec["chessboard"] = None
    fields(spec, "schema", "sources", "patches", "pairs", "rows", "chessboard")
    require(spec["schema"] == SCHEMA, "未知计划")
    src = sources(plan.parent, spec["sources"])
    for item in src.values():
        item.as_kind("field_image", "nameplate", "camera_original")
    for section in ("patches", "pairs", "rows"):
        require(
            isinstance(spec[section], list) and len(spec[section]) <= 64, "任务数量越界"
        )
    report = {
        "schema": SCHEMA,
        "plan_sha256": hashlib.sha256(raw).hexdigest(),
        "images": {},
        "patches": {},
        "pairs": {},
        "rows": {},
        "chessboard": None,
        "maps": {},
        "libraries": {"opencv": cv.__version__, "numpy": np.__version__},
        "signed_off": False,
        "calibrated_asset": False,
    }
    taken = {"intrinsic_map"}

    @lru_cache(maxsize=3)
    def read(uid):
        require(code(uid) in src, "缺少引用原件")
        v = photo(src[uid])
        report["images"][uid] = v.info
        return v

    def unique(entry, *keys):
        fields(entry, "id", *keys)
        name = code(entry["id"])
        require(name.lower() not in taken, "图层重名")
        taken.add(name.lower())
        return name

    if not verify:
        out.mkdir(mode=0o700)
    for p in spec["patches"]:
        uid = unique(p, "source", "rect")
        result, maps = extract(read(p["source"]), p["rect"])
        report["patches"][uid] = result | {"source": p["source"]}
        report["maps"][uid] = _maps(out, verify, uid, maps)
    for p in spec["pairs"]:
        uid = unique(p, "first", "second", "roi")
        first, second = read(p["first"]), read(p["second"])
        size = first.info["camera"]["display_size"]
        bounds(p["roi"], size)
        box = [
            round(v * first.info["size"][i % 2] / size[i % 2])
            for i, v in enumerate(p["roi"])
        ]
        result, maps = pair(first, second, box)
        error = result["plane"]["holdout_p90_px"]
        result["plane"]["review_required"] = error is None or error > 3.0
        report["pairs"][uid] = result
        if maps:
            report["maps"][uid] = _maps(out, verify, uid, maps)
    for r in spec["rows"]:
        uid = unique(r, "source", "points")
        frame = read(r["source"])
        report["rows"][uid] = trace_pitch(
            r["points"], frame.info["camera"]["display_size"]
        ) | {"source": r["source"], "points": r["points"]}
    task = spec["chessboard"]
    if task is not None:
        fields(task, "views", "pattern", "square_mm", "limit_px")
        ids = task["views"]
        require(
            type(ids) is list
            and 8 <= len(ids) <= 64
            and all(code(v) for v in ids)
            and len(set(ids)) == len(ids),
            "标定视角不足或重复",
        )
        base = read(ids[0])
        corners = []
        for uid in ids:
            frame = read(uid)
            require(
                all(
                    base.info[k] == frame.info[k]
                    for k in ("model", "lens", "orientation", "size", "analysis_K")
                ),
                "标定组镜头或画幅不一致",
            )
            corners.append(board_points(frame, task["pattern"]))
        fit = calibrate(
            base.info["size"],
            task["pattern"],
            task["square_mm"],
            corners,
            task["limit_px"],
        )
        report["chessboard"] = fit | {"training": ids[:-1], "holdout": ids[-1]}
        if fit["within_limit"]:
            report["maps"]["intrinsic_map"] = _maps(
                out, verify, "intrinsic_map", optics_grid(fit)
            )
    require(set(report["images"]) == set(src), "存在未核对原件")
    read.cache_clear()
    for source in src.values():
        source.check()
    require(plan.read_bytes() == raw, "计划文件中途发生变化")
    summary = _summary(report)
    for name, doc in [("report", report), ("summary", summary)]:
        payload = (
            json.dumps(
                doc, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False
            )
            + "\n"
        ).encode()
        path = out / (name + ".json")
        if verify:
            require(
                not path.is_symlink() and path.read_bytes() == payload,
                "报告或输出摘要已改变",
            )
        else:
            with path.open("xb") as f:
                f.write(payload)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--verify", action="store_true")
    opts = p.parse_args()
    print(json.dumps(inspect(opts.plan, opts.out, opts.verify), ensure_ascii=False))
