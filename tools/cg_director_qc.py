"""Offline comparison of a pinned inspection prefix and same-camera cut trials."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from frametrace.cg_director_qc import SIDES, covered, inspect_side
from frametrace.cg_gate import check, load_strict
from frametrace.cg_proof import check_packets
from frametrace.cg_render import checked_volume, digest, write
from frametrace.fusion import NAMES, moment, sha


def trials(root, pin):
    path = root / "proof.json"
    data = load_strict(path)
    check(
        sha(path) == pin
        and data["id"] == digest(data["frames"])
        and data["signed_off"] is False,
        "参考包指纹不符",
    )
    sides = covered(data["prefix"])
    check(
        sides and type(data["samples"]) is int and data["samples"] > 0, "参考数据不足"
    )
    rows = data["frames"]
    check(
        [r["frame"] for r in rows] == [f for pair in SIDES for f in pair],
        "切点索引不齐或错序",
    )
    for r in rows:
        f = r["frame"]
        check(r["camera"] == NAMES[moment(f)[0]], "参考机位不符")
        a = r["a"]
        check(
            a["ctrl"]["gains"] == [1, 1, 1]
            and a["ctrl"]["saturation"] == 1
            and a["transform"]["view"] == "AgX"
            and a["transform"]["display"] == "sRGB",
            "参考调色异常",
        )
    return data, {r["frame"]: r for r in rows}, sides


def thumbnail(root, row, key):
    import numpy as np
    from PIL import Image

    obj = row[key]
    f = row["frame"]
    path = root / f"{f}-{key}.png"
    check(
        obj["name"] == path.name
        and not path.is_symlink()
        and path.is_file()
        and sha(path) == obj["sha"],
        "参考图片损坏或被替换",
    )
    with Image.open(path) as im:
        size = (320, 180) if key == "a" else (480, 270)
        check(
            im.size == size and im.mode == "RGB" and im.format == "PNG",
            "参考画面规格不符",
        )
        return np.array(im)


def decode(movie, n, frames, work):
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
        str(movie),
    ]
    res = subprocess.run(
        [
            "ffprobe",
            *common,
            "-select_streams",
            "v",
            "-show_entries",
            "packet=pts_time,duration_time:stream=width,height,pix_fmt,color_space,r_frame_rate",
            "-of",
            "json",
        ],
        check=True,
        capture_output=True,
        timeout=180,
    )
    check_packets(json.loads(res.stdout), n)
    select = "+".join(f"eq(n,{f - 1})" for f in frames)
    graph = f"[0:v:0]select='{select}',split=2[u][p];[u]extractplanes=y[y];[p]scale=480:270:flags=area,format=rgb24[small]"
    command = [
        "ffmpeg",
        "-nostdin",
        "-xerror",
        "-filter_complex_threads",
        "1",
        "-filter_threads",
        "1",
        *common,
        "-filter_complex",
        graph,
    ]
    for k, fmt in (("y", "gray10le"), ("small", "rgb24")):
        command.extend(
            [
                "-map",
                f"[{k}]",
                "-threads",
                "1",
                "-pix_fmt",
                fmt,
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                str(work / k),
            ]
        )
    subprocess.run(command, check=True, timeout=900)
    check(
        (work / "y").stat().st_size == len(frames) * 3840 * 2160 * 2
        and (work / "small").stat().st_size == len(frames) * 480 * 270 * 3,
        "解码帧数有误",
    )


def analyze(work, root, rows, sides):
    import numpy as np

    results = []
    with (work / "y").open("rb") as raw, (work / "small").open("rb") as rgb:
        for pair in sides:
            check(
                rows[pair[0]]["a"]["ctrl"] == rows[pair[1]]["a"]["ctrl"],
                "同机位曝光不一致",
            )
            native = np.fromfile(raw, dtype="<u2", count=2 * 2160 * 3840).reshape(
                2, 2160, 3840
            )
            previews = np.fromfile(rgb, dtype="u1", count=2 * 270 * 480 * 3).reshape(
                2, 270, 480, 3
            )
            archived = [thumbnail(root, rows[f], "master") for f in pair]
            references = [thumbnail(root, rows[f], "a") for f in pair]
            result = inspect_side(pair, native, previews, archived, references)
            result["samples"] = [
                {
                    "frame": f,
                    "master_sha": rows[f]["master"]["sha"],
                    "reference_sha": rows[f]["a"]["sha"],
                }
                for f in pair
            ]
            results.append((result, previews, references, archived))
    return results


def run(root, movie, target, pin, video_sha):
    projects = checked_volume() / "projects"
    for p in (root, movie, target):
        check(
            p.is_absolute()
            and p.resolve() == p
            and projects in p.parents
            and not p.is_symlink(),
            "路径必须在已核验的外盘工程目录",
        )
    check(
        not target.exists() and root not in target.parents and target.parent.is_dir(),
        "请提供新的同级输出位置",
    )
    data, rows, sides = trials(root, pin)
    check(movie.is_file() and sha(movie) == video_sha, "净片指纹不符")
    report = {
        "schema": "cg.director.side.v1",
        "job": data["job"],
        "proof_sha": pin,
        "video_sha": video_sha,
        "samples": data["samples"],
        "denoise": data["denoise"],
        "prefix": data["prefix"],
        "signed_off": False,
        "pending": [list(p) for p in SIDES if p not in sides],
    }
    with TemporaryDirectory(dir=target.parent) as tmp:
        work = Path(tmp)
        decode(movie, data["prefix"], [f for pair in sides for f in pair], work)
        results = analyze(work, root, rows, sides)
        check(
            sha(movie) == video_sha and sha(root / "proof.json") == pin,
            "输入在审片中发生变化",
        )
        report["sides"] = [r[0] for r in results]
        output = work / "review"
        output.mkdir(mode=0o700)
        board(output, results)
        write(output / "report.json", report)
        check(
            checked_volume() / "projects" == projects and not target.exists(),
            "输出位置改变",
        )
        output.rename(target)
    return report


def board(output, results):
    from PIL import Image

    page = [
        """<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>镜证 · 切点复核</title>
<style>body{max-width:1100px;margin:auto;padding:24px;background:#12161b;color:#ebf2f8;font:16px/1.6 system-ui}
section{border-top:1px solid #415061;margin-top:32px}article{display:grid;grid-template-columns:1fr 1fr;gap:12px}
figure{position:relative;margin:0}img,svg{display:block;width:100%}svg{position:absolute;inset:0}input:not(:checked)~section svg{display:none}
small{color:#b6c3ce}a{color:#9ee1fd}label{cursor:pointer}</style>
<h1>镜证 · 切点两侧复核</h1><p>每组上排为待审片，下排依次为同机位参考和封存缩图。只比较同侧相邻帧。未签收。<a href="report.json">完整数据与待验帧</a></p>
<input id="roi" type="checkbox" checked><label for="roi">标出异常区域　橙色为双重提示，青色为单项提示</label>"""
    ]
    for item, preview, ref, archived in results:
        a, b = item["frames"]
        page.append(
            f"<section><h2>{item['camera']} · F{a} → F{b}</h2><p>邻帧匹配 {item['order']['verdict']}　原生 {item['native_count']} 格　反向变化 {item['opposing_motion_count']} 格　参考偏差 {item['reference_count']} 格　重合 {item['overlap_count']} 格</p><article>"
        )
        for label, pair in (("待审", preview), ("独立参考", ref), ("封存", archived)):
            for f, arr in zip(item["frames"], pair, strict=True):
                name = f"{f}-{label}.png"
                Image.fromarray(arr).save(output / name)
                page.append(f'<figure><img alt="{label} F{f}" src="{name}">')
                if label == "待审":
                    page.append(
                        '<svg viewBox="0 0 3840 2160" fill="none" stroke-width="9">'
                    )
                    for reg in item["regions"]:
                        x, y, w, h = reg["xywh"]
                        color = (
                            "#fa3"
                            if "native" in reg["flags"] and reg["cold_reference_flag"]
                            else "#4ef"
                        )
                        page.append(
                            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" stroke="{color}"><title>{", ".join(reg["flags"])} · {x}, {y}</title></rect>'
                        )
                    page.append("</svg>")
                page.append(f"<small>{label} F{f}</small></figure>")
        page.append("</article><p>" + "".join(item["suggestions"]) + "</p></section>")
    (output / "index.html").write_text("".join(page) + "</html>", encoding="utf-8")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("root", "movie", "target"):
        cli.add_argument(arg, type=Path)
    cli.add_argument("--pin", required=True)
    cli.add_argument("--video-sha", required=True)
    result = run(**vars(cli.parse_args()))
    for row in result["sides"]:
        print({k: v for k, v in row.items() if k not in ("regions", "samples")})
