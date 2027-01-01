"""Read-only ordered media edges and verified resume points for local workflows."""

import hashlib
import itertools
import json
import re
import subprocess
from fractions import Fraction

from ..power_review.common import fields
from .cases_core import digest, integer, items, need, sha, token

EXT = {
    "video/mp4": "mp4",
    "video/quicktime": "mov",
    "image/png": "png",
    "image/x-exr": "exr",
}


def media_contract(value):
    fields(value, "mime color fps first stop")
    need(type(value["mime"]) is str and value["mime"] in EXT, "媒体类型不支持")
    need(
        value["color"] in ("bt709", "bt2020", "srgb", "linear", "acescg"),
        "色彩声明不支持",
    )
    rate = value["fps"]
    need(
        type(rate) is str
        and re.fullmatch(r"[1-9][0-9]{0,6}/[1-9][0-9]{0,6}", rate)
        and 1 <= Fraction(rate) <= 240,
        "需精确帧率分数",
    )
    first = integer(value["first"], 0, 10**9)
    stop = integer(value["stop"], first + 1, 10**9)
    if value["mime"].startswith("image/"):
        need(stop == first + 1, "定帧时窗只能占一帧")
    clock = Fraction(rate)
    return {**value, "fps": f"{clock.numerator}/{clock.denominator}"}


def check_media(output, expected):
    need(
        type(output) is dict and "media" in output and "sha256" in output,
        "缺少媒体契约或产物指纹",
    )
    sha(output["sha256"])
    require = media_contract(expected)
    given = media_contract(output["media"])
    for part in require:
        need(given[part] == require[part], "媒体契约不匹配 " + part)


def inspect_movie(file, contract):
    """Check the actual video stream, including reordered B frames, not just its filename."""
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-select_streams",
            "v",
            "-show_entries",
            "stream=time_base,color_space:packet=pts,duration,stream_index:format_tags=major_brand",
            "-of",
            "json",
            str(file.resolve()),
        ],
        capture_output=True,
        timeout=120,
        check=True,
        stdin=subprocess.DEVNULL,
    )
    need(not result.stderr.strip(), "无法完整读取媒体包")
    data = json.loads(result.stdout)
    (stream,) = data["streams"]
    packets = data["packets"]
    qt = data["format"]["tags"]["major_brand"].strip() == "qt"
    need(qt == (contract["mime"] == "video/quicktime"), "视频封装类型不一致")
    need(len(packets) == contract["stop"] - contract["first"], "视频实际帧数不符")
    colors = {"bt709": "bt709", "bt2020nc": "bt2020", "bt2020c": "bt2020"}
    need(
        colors.get(stream.get("color_space")) == contract["color"],
        "视频色彩矩阵不符或未知",
    )
    exact = 1 / (Fraction(contract["fps"]) * Fraction(stream["time_base"]))
    ticks = sorted((p["pts"], p["duration"]) for p in packets)
    need(
        all(
            type(x) is int
            and type(dt) is int
            and dt > 0
            and abs(x - ticks[0][0] - i * exact) < 1
            and abs(dt - exact) < 1
            for i, (x, dt) in enumerate(ticks)
        )
        and all(a[0] < b[0] for a, b in itertools.pairwise(ticks)),
        "实际时间戳或帧率不符",
    )


def inspect_payload(file, contract):
    if contract["mime"].startswith("video/"):
        inspect_movie(file, contract)
    elif contract["mime"] == "image/png":
        from PIL import Image

        need(contract["color"] == "srgb", "PNG 预览须声明 sRGB")
        with Image.open(file, formats=["PNG"]) as im:
            need(getattr(im, "n_frames", 1) == 1, "不接受多帧图像代替定帧")
            im.verify()
        with Image.open(file, formats=["PNG"]) as im:
            im.load()
    else:
        from ..cg_negative import open_linear
        from ..cg_negative_layers import SCHEMA, read_layers

        need(contract["color"] == "linear", "底片须声明线性工作空间")
        try:
            import OpenEXR as exr

            with exr.File(str(file), header_only=True, num_threads=1) as info:
                layered = info.header().get("ftSchema") == SCHEMA
            if layered:
                _, manifest = read_layers(file)
                frame = manifest["frame"]
            else:
                _, header = open_linear(file)
                frame = header["ftFrame"]
            need(frame == contract["first"] + 1, "EXR 源帧不匹配")
        except (RuntimeError, ImportError) as exc:
            raise ValueError("EXR 无法解码或缺少依赖") from exc


def signature_of(file):
    st = file.stat()
    return (st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns, st.st_mtime_ns)


def workflow(nodes, previous=None, folder=None, *, record=False):
    """Validate every ordered edge before reading any prior artifact. No worker calls."""
    items(nodes, 500)
    need(
        (previous is None and folder is not None)
        if record
        else (previous is None) == (folder is None),
        "恢复需同时提供历史清单和产物目录，建档仅提供产物目录",
    )
    if folder is not None:
        need(
            folder.is_dir()
            and not folder.is_symlink()
            and (record or type(previous) is dict),
            "历史目录无效",
        )
    declared = {}
    names = set()
    edges = 0
    for row in nodes:
        fields(row, "id recipe inputs media")
        key = token(row["id"])
        need(key.casefold() not in names, "节点编号重复")
        names.add(key.casefold())
        sha(row["recipe"])
        output = media_contract(row["media"])
        parents = []
        for edge in items(row["inputs"], 128, True):
            fields(edge, "$from expect")
            source = token(edge["$from"])
            need(source in declared, "引用成环、前指或缺件")
            need(
                declared[source]["output"] == media_contract(edge["expect"]),
                "前驱与下游媒体契约冲突",
            )
            parents.append(source)
        edges += len(parents)
        need(edges <= 4096, "依赖边过多")
        declared[key] = {"output": output, "recipe": row["recipe"], "parents": parents}
    result = {}
    for key, node in declared.items():
        causes = [name for name in node["parents"] if result[name]["state"] != "reuse"]
        dependencies = [
            (name, result[name]["signature"], result[name].get("sha256"))
            for name in node["parents"]
        ]
        signature = digest([key, node["recipe"], node["output"], dependencies])
        state = {
            "signature": signature,
            "state": "rebuild",
            "reason": "new",
            "parents_changed": causes,
        }
        result[key] = state
        if causes:
            state["reason"] = "upstream_changed"
            continue
        if not record and (previous is None or key not in previous):
            continue
        if not record:
            prior = previous[key]
            fields(prior, "signature sha256")
            if sha(prior["signature"]) != signature:
                state["reason"] = "recipe_or_edge_changed"
                continue
        file = folder / (key + "." + EXT[node["output"]["mime"]])
        if file.is_symlink() or not file.is_file() or not file.stat().st_size:
            need(not record, "建档缺少产物")
            state["reason"] = "missing_payload"
            continue
        stamp = signature_of(file)
        with file.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if not record and actual != sha(prior["sha256"]):
            state["reason"] = "digest_mismatch"
            continue
        try:
            inspect_payload(file, node["output"])
            need(
                not file.is_symlink() and stamp == signature_of(file),
                "文件在检查期间改变",
            )
        except (
            OSError,
            ValueError,
            KeyError,
            subprocess.SubprocessError,
            ZeroDivisionError,
        ) as exc:
            if record:
                raise ValueError(f"不能建档，媒体与声明不匹配 {key}") from exc
            state["reason"] = "probe_failed"
            continue
        state.update(state="reuse", reason="verified", sha256=actual)
    if record:
        return {
            key: {"signature": r["signature"], "sha256": r["sha256"]}
            for key, r in result.items()
        }
    return {
        "nodes": result,
        "edges": edges,
        "execute": [k for k, v in result.items() if v["state"] != "reuse"],
        "orders": 0,
        "signed_off": False,
    }
