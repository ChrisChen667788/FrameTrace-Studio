"""Package the anonymous paired86 archive or prepare local calibration clips."""

import argparse
import base64
import json
import re
import sys
from pathlib import Path
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from frametrace.paired86 import fingerprint, hashfile, need

LIMIT = 120 * 1024 * 1024


def movie(data):
    need(data[4:8] == b"ftyp", "不是 MP4")
    return base64.b64encode(data).decode("ascii")


def paired(path, digest):
    need(hashfile(path) == digest, "盲包与主持人登记的摘要不一致")
    with ZipFile(path) as z:
        need(
            len(set(z.namelist())) == len(z.namelist())
            and sum(i.file_size for i in z.infolist()) <= LIMIT
            and z.getinfo("score.json").file_size <= 262144,
            "重复条目或超出离线页上限",
        )
        form = json.loads(z.read("score.json"))
        need(
            bool(re.fullmatch("[0-9a-f]{64}", form["digest"]))
            and bool(form["answers"])
            and not form["judge"],
            "没有可评成对作品或非空白评分表",
        )
        items = []
        for key, row in form["answers"].items():
            need(
                re.fullmatch("[a-f0-9]{10}", key)
                and all(row[s] is None for s in "AB")
                and not row["reason"],
                "无效题号或分数已写入",
            )
            pair = [movie(z.read(f"{key}-{side}.mp4")) for side in "AB"]
            need(pair[0] != pair[1], "同一视频")
            items.append({"key": key, "prompt": row["prompt"], "pair": pair})
        return {
            "paired": True,
            "items": items,
            "digest": form["digest"],
            "package": digest,
        }


def calibration(path):
    plan = json.loads((path / "frozen.json").read_text())
    need(fingerprint(plan["plan"]) == plan["digest"], "冻结输入变更")
    items = []
    size = 0
    for key, spec in plan["plan"]["tests"].items():
        need(key in ("Mine", "Heat", "Bank"), "未知样片")
        video = path / "candidates" / f"{key}.mp4"
        check = json.loads(video.with_name(f"{key}-check.json").read_text())
        size += video.stat().st_size
        need(
            size <= LIMIT
            and check["sha"] == hashfile(video)
            and check["task"] == fingerprint(spec),
            "文件或题目变更",
        )
        items.append(
            {"key": key, "prompt": spec["prompt"], "pair": [movie(video.read_bytes())]}
        )
    return {"paired": False, "items": items, "digest": plan["digest"]}


def render(data, output):
    template = Path(__file__).with_suffix(".html").read_text()
    embedded = json.dumps(data, ensure_ascii=True, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    with output.open("x", encoding="utf-8") as f:
        f.write(template.replace("/*PACKAGE*/null", embedded))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--review", type=Path, help="review.zip from paired86 seal")
    mode.add_argument(
        "--samples", type=Path, help="Folder with frozen.json and candidates/"
    )
    p.add_argument("--sha", help="Pinned SHA256 of the anonymous review.zip")
    p.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    render(
        paired(args.review, args.sha) if args.review else calibration(args.samples),
        args.out,
    )
