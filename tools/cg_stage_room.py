"""Build a portable, read-only surface diagnostic. Only selected summaries and pinned images travel."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path

from frametrace.cg_field import require
from frametrace.cg_gate import load_strict
from frametrace.cg_render import checked_volume, digest
from frametrace.fusion import sha
from tools.cg_finishing_stage import verify

UI = Path(__file__).resolve().parents[1] / "client/public/cg"


def compact(data, keys):
    require(data["signed_off"] is False, "不接受签收声明")
    return {k: data[k] for k in keys.split()}


def physics(source, pin):
    from frametrace.cg_refine import digest as freeze

    r = load_strict(source)
    require(
        freeze(r) == pin and r["signed_off"] is False and r["calibrated"] is False,
        "需要未标定试验原报告",
    )
    return compact(
        {**r["summary"], "signed_off": False},
        "baseline_internal_nms coupled_internal_nms coupled_energy_residual_j coupled_broken time_rms_mm convergence_proven",
    )


def precision(folder, pin):
    from frametrace.industrial_review.common import digest as freeze

    data = load_strict(folder / "report.json")
    section = folder / "section.csv"
    require(
        freeze(data) == pin
        and not section.is_symlink()
        and sha(section) == data["section_sha256"],
        "量测报告或剖面已变更",
    )
    return compact(data, "bore_count gap_mm overlap_mm3 first_contact_s volume_mm3")


def playback(folder, pin):
    from tools.cg_playback_stage import open_checked

    r = open_checked(folder, pin)
    require(
        r["verified_frames"] == r["dirty_frames"]
        and r["cache_peak_bytes"] <= r["cache_budget_bytes"],
        "剪辑回读不完整或越过预算",
    )
    return compact(
        r,
        "verified_frames verified_samples proxy_frames source_frames cache_peak_bytes",
    )


def picture(folder, item):
    name, pin = item
    path = folder / name
    require(
        path.parent == folder
        and not path.is_symlink()
        and path.stat().st_size <= 3 * 1024 * 1024,
        "代理越界",
    )
    raw = path.read_bytes()
    require(
        hashlib.sha256(raw).hexdigest() == pin and raw.startswith(b"\x89PNG\r\n\x1a\n"),
        "代理图像损坏",
    )
    return "data:image/png;base64," + base64.b64encode(raw).decode("ascii")


def data_for(folder, pin, extra):
    data = verify(folder, pin)
    records = []
    for row in data["observations"]:
        if row["state"] == "deferred":
            continue
        images = {k: picture(folder, v) for k, v in row["images"].items()}
        records.append({**row, "images": images})
    require(records, "尚无已测的同机位帧对")
    other = {}
    for key, reader in (
        ("physics", physics),
        ("precision", precision),
        ("playback", playback),
    ):
        if extra.get(key):
            src, expected = extra[key]
            other[key] = reader(Path(src), expected)
    return {
        "pairs": records,
        "pin": pin,
        "prefix": data["prefix"],
        "budget": data["budget"],
        "other": other,
        "signed_off": False,
    }


def html(raw):
    value = json.dumps(raw, ensure_ascii=False, allow_nan=False).replace("<", "\\u003c")
    return (
        (UI / "surface.html")
        .read_text(encoding="utf-8")
        .replace(
            '<link href="surface.css" rel="stylesheet">',
            "<style>" + (UI / "surface.css").read_text() + "</style>",
        )
        .replace(
            '<script src="surface.js"></script>',
            "<script>window.ftSurface="
            + value
            + ";</script><script>"
            + (UI / "surface.js").read_text()
            + "</script>",
        )
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("pin")
    p.add_argument("out", type=Path)
    for name in ("physics", "precision", "playback"):
        p.add_argument("--" + name, nargs=2, metavar=("SOURCE", "PIN"))
    a = p.parse_args()
    root = checked_volume()
    require(
        a.out.suffix == ".html"
        and a.out.resolve() == a.out
        and (not root or root / "projects" in a.out.parents),
        "需新的本地 HTML 文件",
    )
    for item in [
        a.folder,
        *(Path(pair[0]) for pair in (a.precision, a.playback) if pair),
    ]:
        require(item.resolve() not in a.out.parents, "输出与原件目录重叠")
    data = data_for(a.folder, a.pin, vars(a))
    page = html(data)
    with a.out.open("x", encoding="utf-8") as f:
        f.write(page)
    print(
        json.dumps(
            {
                "pairs": len(data["pairs"]),
                "data": digest(data),
                "sha256": sha(a.out),
                "signed_off": False,
            }
        )
    )


if __name__ == "__main__":
    main()
