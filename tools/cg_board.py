"""Write a local-only offline review page. Include curated relative links, no customer raw records."""

import argparse
import json
from pathlib import Path

from frametrace.cg_board import catalog
from frametrace.cg_render import read
from frametrace.fusion import sha
from frametrace.storage_profile import storage_root

UI = Path(__file__).resolve().parents[1] / "client/public/cg"


def publish(folder, queue):
    base = storage_root()
    if base and (
        not folder.resolve().is_relative_to(base / "projects")
        or not queue.resolve().is_relative_to(base / "render")
    ):
        raise ValueError("需使用项目盘")
    status = read(queue / "status.json")
    plan = read(queue / "plan.json")
    if (
        plan["job"] != status["job"]
        or plan["blend"] != sha(folder / "final/work/湿磨装配-材质细化.blend")
        or status["requested"] != 1440
        or plan["width"] != 3840
    ):
        raise ValueError("必须绑定本工程的 UHD 全片任务")
    links = [
        ["4K 实时版", "review/Metal-UHD.mp4"],
        ["Cycles 首帧预览", "review/Cycles-first.jpg"],
        ["六镜精渲小样 · 前版轨迹", "review/Cycles-72.mp4"],
        ["现场核对", "field/现场核对.html"],
        ["第 11 句复听", "sound/复听-第11句.wav"],
        ["深度报告", "final/review/fusion-qc.json"],
        ["尺度对照", "fluid/similarity.json"],
    ]
    if not all((folder / path).is_file() for _, path in links):
        raise ValueError("缺少审片附件")
    payload = json.dumps(
        {"progress": status, "links": links, "catalog": catalog()}, ensure_ascii=False
    ).replace("<", "\\u003c")
    html = (
        (UI / "index.html")
        .read_text()
        .replace(
            '<a class="engineeringLink" href="/cg/engineering.html">工程复验</a>', ""
        )
        .replace(
            '<a id="exact" href="./timeline.html" target="_blank" rel="noopener">按片源时间戳逐帧复核 ↗</a>',
            "",
        )
        .replace(
            '<a href="./production.html" target="_blank" rel="noopener">打开商业画质复核台 ↗</a>',
            "",
        )
    )
    html = html.replace(
        '<link rel="stylesheet" href="cg.css">',
        "<style>" + (UI / "cg.css").read_text() + "</style>",
    )
    html = html.replace(
        '<script src="cg.js"></script>',
        "<script>window.cgReview="
        + payload
        + ";\n"
        + (UI / "cg.js").read_text()
        + "</script>",
    )
    out = folder / "镜证-湿磨审片.html"
    tmp = out.with_suffix(".partial")
    with tmp.open("x") as f:
        f.write(html)
    tmp.replace(out)
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder", type=Path)
    p.add_argument("queue", type=Path)
    args = p.parse_args()
    print(publish(args.folder, args.queue))
