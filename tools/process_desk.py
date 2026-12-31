"""Assemble an offline, owner-only review from a verified process edit."""

import argparse
import json
from pathlib import Path

from tools.process_cut import ORDER, SHOTS
from tools.process_reel import read
from tools.render_scene import digest
from tools.verify_assembly import require


def page(root, folders):
    info = read(root / "cut", "review.json")
    require(
        info["timeline"] == [list(t) for t in ORDER]
        and digest(root / "cut" / "film.mp4") == info["sha256"]
        and len(info["rgb_mae"]) == info["frames"] == 672,
        "合辑不匹配",
    )
    cards = []
    for name, directory in zip(SHOTS, folders, strict=True):
        require(
            directory.isascii()
            and directory.replace("-", "").replace("_", "").isalnum(),
            "需提供直属子目录",
        )
        folder = root / directory
        proof = read(folder / "master", "verified.json")
        require(
            proof["clip"] == info[name]["source"]
            and digest(folder / "master" / "scene.blend") == proof["scene"],
            "分镜与合辑不匹配",
        )
        review = read(folder, "review.json")
        choice = read(folder, "selection.json")
        summary = {
            "id": directory,
            "selected": proof["selected"],
            "diagnosis": review["proposal"]["diagnosis"],
            "pick": review["receipt"].get(
                "actual", review["receipt"].get("mode", "unknown")
            ),
            "post": info[name]["post_metrics"],
            "raw": proof["sample_metrics"],
            "takes": [],
        }
        for label in ("initial", "revision", "protected"):
            if label == "revision" and not choice["attempted"]:
                continue
            if label == "protected" and not (folder / "recovery.json").exists():
                continue
            param = read(folder / label, "task.json")["controls"]
            metric = (
                choice["before" if label == "initial" else "after"]
                if label != "protected"
                else read(folder, "recovery.json")["after"]
            )
            summary["takes"].append(
                {"label": label, "settings": param, "metrics": metric}
            )
        cards.append(summary)
    data = {
        "cards": cards,
        "photo": (root / "calibrate" / "实拍标定.html").is_file(),
        "peak": max(info["rgb_mae"]),
    }
    text = Path(__file__).with_name("process_desk.html").read_text(encoding="utf-8")
    blob = (
        json.dumps(data, ensure_ascii=False, allow_nan=False)
        .replace("<", r"\u003c")
        .replace("&", r"\u0026")
    )
    dest = root / "工艺审片台.html"
    with dest.open("x", encoding="utf-8") as f:
        f.write(text.replace("__REVIEW_DATA__", blob))
    return dest


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("root", type=Path)
    args.add_argument("folders", nargs=4)
    print(page(**vars(args.parse_args())))
