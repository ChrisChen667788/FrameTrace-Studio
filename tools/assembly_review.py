"""Local playback and matched stills for a set of verified assembly renders."""

import argparse
import hashlib
import json
import re
import subprocess
from pathlib import Path

from frametrace.assembly_direction import N
from tools.assemble_routed_film import probe
from tools.render_scene import digest
from tools.verify_assembly import load, require, verify

FOLDER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


def child(base, name):
    require(bool(FOLDER.fullmatch(name)), "子目录名仅允许英文、数字、下划线及短横线")
    folder = base / name
    require(folder.is_dir() and not folder.is_symlink(), "请使用直属渲染目录")
    return folder


def packets(src):
    data = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-select_streams",
            "v:0",
            "-show_packets",
            "-show_data_hash",
            "sha256",
            "-show_entries",
            "packet=data_hash",
            "-of",
            "json",
            src,
        ],
        timeout=80,
    )
    return [p["data_hash"] for p in json.loads(data)["packets"]]


def make_reel(base, names):
    dest = base / "assembly-reel.mp4"
    # The local concat demuxer may insert SPS/PPS, so disable auto-conversion
    # to keep each encoded frame byte-identical to the approved take.
    lines = "".join(f"file '{n}/film.mp4'\n" for n in names)
    listing = base / "assembly-reel.ffconcat"
    with listing.open("x", encoding="ascii") as f:
        f.write(lines)
    try:
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-n",
                "-xerror",
                "-f",
                "concat",
                "-safe",
                "1",
                "-auto_convert",
                "0",
                "-protocol_whitelist",
                "file",
                "-i",
                listing,
                "-map",
                "0:v:0",
                "-c",
                "copy",
                "-an",
                "-map_metadata",
                "-1",
                "-movflags",
                "+faststart",
                dest,
            ],
            check=True,
            timeout=150,
        )
    finally:
        listing.unlink()
    probe(dest, "装配合辑", N * len(names), False)
    originals = [p for name in names for p in packets(base / name / "film.mp4")]
    require(
        len(originals) == N * len(names) and packets(dest) == originals,
        "合辑帧与分镜不符",
    )
    return digest(dest)


def review(page, shots, references=(), *, reel=False):
    """All paths in the page are relative. The page is for the owner only."""
    base = page.parent.resolve()
    require(
        1 <= len(shots) <= 12 and len(set(shots)) == len(shots),
        "请提供 1–12 个不同镜头",
    )
    require(page.suffix == ".html" and not page.exists(), "请指定新的 HTML 文件")
    refs = dict(references)
    require(
        len(refs) == len(references) and refs.keys() <= set(shots), "原棚与镜头对应有误"
    )
    cards = []
    for name in shots:
        folder = child(base, name)
        prior = child(base, refs[name]) if name in refs else None
        checked = verify(folder, prior)
        doc = load(folder, "assembly.json")
        direct = load(folder, "direction.json")
        s = doc["settings"]
        require(s["motion"] and not s["reference"], "主镜头需提供新版动画")
        require(checked["video"]["frames"] == N and doc["frames"] == N, "动画帧数有误")
        cards.append(
            {
                "id": name,
                "ref": refs.get(name),
                "kind": "drive" if s.get("drive") else s["kind"],
                "intent": direct["intent"],
                "lights": [x[5] for x in direct["lights"]],
                "lens": [round(x["lens"], 2) for x in doc["motion"]],
                "rpm": [round(x["measured_rpm"], 4) for x in checked["rotors"]],
                "parts": sum(x["parts"] for x in checked["rotors"]),
                "surfaces": len(doc["surfaces"]),
                "environment": doc["environment_objects"],
                "error": checked["video"]["max_rgb_mae"],
                "samples": checked["contact_samples"],
                "hash": checked["scene_sha256"],
                "width": s["width"],
                "spp": s["film_samples"],
            }
        )
    template = (
        Path(__file__).with_name("assembly_review.html").read_text(encoding="utf-8")
    )
    info = {"shots": cards, "reel": make_reel(base, shots) if reel else None}
    script = (
        json.dumps(info, ensure_ascii=False, allow_nan=False)
        .replace("<", r"\u003c")
        .replace("&", r"\u0026")
    )
    with page.open("x", encoding="utf-8") as f:
        f.write(template.replace("__ASSEMBLY_DATA__", script))
    return hashlib.sha256(page.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("page", type=Path)
    p.add_argument("shots", nargs="+")
    p.add_argument(
        "--reference",
        action="append",
        nargs=2,
        metavar=("SHOT", "ORIGINAL"),
        default=[],
    )
    p.add_argument("--reel", action="store_true")
    args = p.parse_args()
    try:
        print(review(args.page, args.shots, args.reference, reel=args.reel))
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        subprocess.SubprocessError,
    ) as exc:
        p.exit(2, f"审片页未完成 · {exc}\n")


if __name__ == "__main__":
    main()
