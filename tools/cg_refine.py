"""CPU-only wet-mill study, explicit source comparison and laboratory intake."""

import argparse
import csv
import json
from dataclasses import replace
from pathlib import Path

from frametrace import cg_refine as model
from frametrace import cg_refine_grid as grid
from frametrace import cg_refine_lab as lab
from frametrace.cg_field import digest, require
from frametrace.cg_field_samples import _unique
from frametrace.storage_profile import storage_root

IMPACT_FRAMES = 14
CASES = ((8, 480), (8, 768), (8, 960), (10, 960), (12, 960))


def read(path):
    require(
        not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= 16 * 1024**2,
        "需完整、本机的计算文件",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def write(path, doc):
    payload = json.dumps(
        doc, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()
    with path.open("xb") as f:
        f.write(payload)


def files(folder, n, hz, impact=False):
    suffix = f"-f{IMPACT_FRAMES}" if impact else ""
    return folder / f"sph-{n}-{hz}{suffix}.json"


def sweep(folder, impact=False):
    folder.mkdir(mode=0o700)
    if impact:
        baseline = model.study(replace(model.BASE, fluid_hz=480))
        model.verify(baseline)
        write(files(folder, 8, 480), baseline)
    for n, hz in CASES:
        frames = IMPACT_FRAMES if impact else model.BASE.frames
        data = model.study(replace(model.BASE, across=n, fluid_hz=hz, frames=frames))
        model.verify(data)
        write(files(folder, n, hz, impact), data)


def summary(report):
    a, b, c = report["spatial"]["levels"]
    xyz = report["spatial"]["delta"]
    fluid = report["temporal"]["delta"]
    old = report["source"]["baseline"]
    hi = report["cases"]["12-960"]
    waiting = [
        "能量残差和粒度误差仍需独立核对",
        "需实测衬板、装料、流变及接触参数",
        "本次只加密流体，54 个离散元固体未加密，未证明收敛",
    ]
    if report["short_window"]:
        waiting.append("三档对比仅覆盖初始冲击，尚缺全时段加密对照")
    if report["field"]["pending"]:
        waiting.append("现场尚缺筛析配对或留样破碎证据")
    return {
        "title": "矿样与流固计算复核",
        "metrics": {
            "五组对照时窗": f"{hi['case']['frames']} 个时刻，{(hi['case']['frames'] - 1) / model.FPS:.3f} s",
            "每半径流体间距数": f"{a} / {b} / {c}",
            "等质量液体粒子": " / ".join(
                str(report["cases"][f"{n}-960"]["n"]) for n in (a, b, c)
            ),
            "各组液体质量": f"{hi['mass_kg']:.1f} kg",
            "空间轨迹 RMS 差": f"{xyz[0]['xyz_rms_mm']:.2f} → {xyz[1]['xyz_rms_mm']:.2f} mm",
            "时间轨迹 RMS 差": f"{fluid[0]['xyz_rms_mm']:.2f} → {fluid[1]['xyz_rms_mm']:.2f} mm",
            "空间液面包络 RMS 差": f"{xyz[0]['surface_rms_mm']:.2f} → {xyz[1]['surface_rms_mm']:.2f} mm",
            "时间液面包络 RMS 差": f"{fluid[0]['surface_rms_mm']:.2f} → {fluid[1]['surface_rms_mm']:.2f} mm",
            "高密度组断键": f"{hi['broken']} / 72",
            "原片全时段未归因能量": f"{old['energy']['unattributed_before_j']:.1f} → {old['energy']['unattributed_j']:.1f} J",
            "高密度组未归因能量": f"{hi['energy']['unattributed_j']:.1f} J",
            "原始算例复核": f"{report['source']['frames_matched']} 个时刻",
            "收敛结论": "未证实",
        },
        "pending": waiting,
        "signed_off": False,
    }


def report(folder, source, field, impact=False):
    origin = read(source)
    meta = read(field)
    require(
        meta["schema"] == "frametrace.cg-field.v1" and type(meta["pending"]) is list,
        "现场报告类型错误",
    )
    series = [read(files(folder, n, hz, impact)) for n, hz in CASES]
    base = read(files(folder, 8, 480)) if impact else series[0]
    source_check = model.match_source(origin, base)
    require(
        model.verify(base) == replace(model.BASE, fluid_hz=480), "原始工况与目标不符"
    )
    frames = IMPACT_FRAMES if impact else model.BASE.frames
    if impact:
        require(
            series[0]["samples"] == base["samples"][:frames]
            and series[0]["observations"] == base["observations"][:frames]
            and series[0]["events"]
            == [e for e in base["events"] if e["t"] < (frames - 1) / model.FPS],
            "短时段基准与完整运行不一致",
        )
    for (n, hz), row in zip(CASES, series, strict=True):
        require(
            row["case"]
            == vars(replace(model.BASE, across=n, fluid_hz=hz, frames=frames)),
            "试验条目与目标不符",
        )
    pending = sorted(
        set(meta["pending"]) & {"impact_holdout", "paired_sieve", "overflow_sieve"}
    )
    return {
        "schema": "frametrace.cg.refinement-report.1",
        "short_window": impact,
        "source": source_check
        | {
            "file_sha256": digest(source),
            "baseline_signature": model.digest(base),
            "baseline": {
                "energy": base["energy"],
                "broken_in_window": series[0]["broken"],
            },
        },
        "field": {
            "sha256": digest(field),
            "pending": pending,
            "used_for_calibration": False,
        },
        "cases": {
            f"{n}-{hz}": {
                k: v
                for k, v in r.items()
                if k not in ("samples", "events", "observations")
            }
            for (n, hz), r in zip(CASES, series, strict=True)
        },
        "spatial": model.compare_series(series[2:], "across"),
        "temporal": model.compare_series(series[:3], "fluid_hz"),
        "signed_off": False,
        "calibrated": False,
        "simulation_updates": [],
    }


def blank(folder):
    folder.mkdir(mode=0o700)
    for kind in ("impact", "blank"):
        with (folder / (kind + ".csv")).open("x", newline="") as f:
            csv.writer(f).writerow(lab.TRACE)
    write(
        folder / "intake.json",
        {
            "sources": [],
            "limits": {
                "mass_g": None,
                "travel_mm": None,
                "force_n": None,
                "max_gap_s": None,
            },
            "feed_product": None,
            "trials": [],
            "recovery_pct": None,
            "max_error_pp": None,
        },
    )


def resolution(folder, study, audits, with_support=False):
    temporal = [
        read(files(folder if hz == 1920 else study, 8, hz)) for hz in grid.LEVELS
    ]
    spatial = [temporal[1], read(files(study, 10, 960)), read(files(study, 12, 960))]

    def load(prefix):
        return [
            read((folder if hz == 1920 else audits) / f"{prefix}-8-{hz}.json")
            for hz in grid.LEVELS
        ]

    return grid.report(
        read(study / "refinement.json"),
        temporal,
        spatial,
        load("audit"),
        load("support") if with_support else None,
    )


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for a in (
        "probe",
        "probe-verify",
        "double-time",
        "resolution",
        "resolution-verify",
        "sweep",
        "report",
        "verify",
        "blank",
        "lab",
        "lab-verify",
    ):
        parser = sub.add_parser(a)
        parser.add_argument("dest", type=Path)
        if a in ("resolution", "resolution-verify"):
            parser.add_argument("--study", type=Path, required=True)
            parser.add_argument("--audits", type=Path, required=True)
            parser.add_argument("--support", action="store_true")
        if a in ("sweep", "report", "verify"):
            parser.add_argument(
                "--impact",
                action="store_true",
                help="keep full-length baseline and contrast only the first 14 samples",
            )
        if a in ("report", "verify", "probe", "probe-verify"):
            parser.add_argument("--source", required=True, type=Path)
        if a in ("report", "verify"):
            parser.add_argument("--field", required=True, type=Path)
        if a in ("lab", "lab-verify"):
            parser.add_argument("--manifest", required=True, type=Path)
    args = p.parse_args(argv)
    root = storage_root()
    folder = args.dest
    if root and root / "projects" not in folder.resolve().parents:
        p.error("使用外盘独立工程目录")
    if args.action in ("probe", "probe-verify"):
        from frametrace.cg_fluid_probe import report as probe

        measured = probe(read(args.source))
        if args.action == "probe":
            write(folder, measured)
        require(
            model.digest(read(folder)) == model.digest(measured), "速度探针复核不匹配"
        )
        print(json.dumps(measured["leave_one_velocity_out"], allow_nan=False))
    elif args.action == "double-time":
        folder.mkdir(mode=0o700)
        data, audit = grid.refine_time()
        write(files(folder, 8, 1920), data)
        write(folder / "audit-8-1920.json", audit)
    elif args.action in ("resolution", "resolution-verify"):
        result = resolution(folder, args.study, args.audits, args.support)
        out = folder / (
            "resolution-support.json" if args.support else "resolution.json"
        )
        if args.action == "resolution":
            write(out, result)
        require(
            model.digest(read(out)) == model.digest(result),
            "分辨率试验或诊断报告已变化",
        )
        print(
            json.dumps(
                {
                    "energy_residual_j": [r["final_j"] for r in result["balances"]],
                    "convergence_proven": result["convergence_proven"],
                },
                allow_nan=False,
            )
        )
    elif args.action == "lab":
        write(folder, lab.evaluate(args.manifest))
    elif args.action == "lab-verify":
        require(read(folder) == lab.evaluate(args.manifest), "矿样原件或复算结果不匹配")
        print("矿样计算可复现，仍需独立签收")
    elif args.action == "blank":
        blank(folder)
    elif args.action == "sweep":
        sweep(folder, args.impact)
    else:
        doc = report(folder, args.source, args.field, args.impact)
        out = folder / "refinement.json"
        small = folder / "summary.json"
        digest_doc = summary(doc)
        if args.action == "verify":
            require(read(out) == doc and read(small) == digest_doc, "复算结果不匹配")
        else:
            require(not out.exists() and not small.exists(), "已有报告，请换目录")
            write(out, doc)
            write(small, digest_doc)
        print(json.dumps(digest_doc, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
