"""Replay a private field cadence report against a cached RGB24 stream without reopening originals."""

import argparse
import base64
import hashlib
import io
import subprocess
from pathlib import Path

from PIL import Image

from frametrace.cg_evidence import FRAME_BYTES, measure
from frametrace.cg_field import Source, digest, require
from frametrace.cg_field_motion import HEIGHT, MAX_FRAMES, WIDTH, probe
from frametrace.storage_profile import storage_root
from tools.cg_field import SCHEMA, _json, encode


def _plot(strip):
    """Columns are frames. Rows are R-G averages in the stabilized crop, no interpolation."""
    h = len(strip[0])
    image = Image.new("L", (len(strip), h))
    image.frombytes(
        bytes(
            max(0, min(255, round(80 + v)))
            for row in zip(*strip, strict=True)
            for v in row
        )
    )
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return base64.b64encode(stream.getvalue()).decode("ascii")


def html(result, strips):
    panels = []
    for side, v in zip(["左侧", "右侧"], result["bands"], strict=True):
        strip = strips[v["dx"]]
        main = v["probes"][1]
        a, b = main["correlations"]
        sign = "↓" if a["median_px_s"] > 0 else "↑"
        panels.append(f"""<section><h2>{side} {sign}　{a["median_px_s"]:+.1f} px/s</h2>
<img alt="{side}随动色差时空图" src="data:image/png;base64,{_plot(strip)}">
<p>0 s　→　{result["sample_span_s"]:.3f} s</p>
<table><tr><th>测法</th><th>有效帧对</th><th>px/s</th></tr>
<tr><td>相邻帧</td><td>{a["valid_pairs"]}/{a["total_pairs"]}</td><td>{a["median_px_s"]:+.2f}</td></tr>
<tr><td>隔帧</td><td>{b["valid_pairs"]}/{b["total_pairs"]}</td><td>{b["median_px_s"]:+.2f}</td></tr>
<tr><td>相位拟合</td><td>全段</td><td>{main["phase"]["px_s"]:+.2f}</td></tr></table></section>""")
    return f"""<!doctype html><html lang="zh"><meta charset=utf-8><meta name="viewport" content="width=device-width,initial-scale=1">
<title>现场影像 · 表观运动复核</title>
<style>body{{background:#101419;color:#ecf1f5;margin:5vw auto;max-width:940px;padding:0 18px;font:16px/1.7 system-ui;font-variant-numeric:tabular-nums}}h1{{font-size:clamp(24px,4vw,36px);margin:.2em 0}}h2{{font-size:21px}}b,h2{{color:#7bd4ca}}p,li{{color:#becad6}}article{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:20px}}section{{background:#1b232e;padding:0 20px 24px;border-radius:10px}}img{{width:100%;height:220px;image-rendering:pixelated}}table{{width:100%;text-align:right}}th:first-child,td:first-child{{text-align:left}}td,th{{border-bottom:1px solid #344053;padding:6px}}footer{{color:#ffc86a}}</style>
<b>镜证　/　私有证据　/　影像缓存</b><h1>同一段现场画面，两侧如何运动？</h1>
<p>{result["frame_count"]} 帧 · 480 × 270 · 特征重复 {result["apparent_hz"]:.2f} Hz。复核 {result["center_matches"]} 个跟踪中心及 {result["contrast_matches"]} 个色差信号。图中横轴为片段时间，纵轴沿画面向下为正。亮纹表示红绿通道差较大。</p>
<article>{"".join(panels)}</article><p>两种算法共享同一代理片。速度以分析图像素计，不能换算为设备转速。原片的播放速度、镜像和采集时钟尚未复验。</p>
<h2>物理标定还需要什么？</h2><ul><li>设备实测工作内径、衬板厚度和清晰铭牌，附同机检修记录。</li><li>原速相机文件、每圈标记数和同时段转速计记录。</li><li>同一工况的溢流干筛表、成对给排料筛余与样品交接单。</li><li>多能级落锤重复试验、实际能量损耗与独立留样复核。</li></ul>
<footer>仅供镜头运动对照 · 未写入仿真 · 未独立验收</footer></html>""".encode()


def verify_decode(clip, tracking, raw):
    """Optionally compare all samples and presentation timestamps with a remounted source."""
    src = Source(
        tracking["source"],
        tracking["kind"],
        clip.resolve(strict=True) if not clip.is_symlink() else clip,
        tracking["sha256"],
    ).check()
    info = probe(src)
    require(all(tracking[k] == v for k, v in info.items()), "视频时基或尺寸不一致")
    decoded = subprocess.check_output(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-xerror",
            "-protocol_whitelist",
            "file",
            "-f",
            "mov",
            "-i",
            str(src.path),
            "-map",
            "0:v:0",
            "-an",
            "-frames:v",
            str(len(info["pts"]) + 1),
            "-fps_mode",
            "passthrough",
            "-vf",
            f"scale={WIDTH}:{HEIGHT}",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            "-",
        ],
        stderr=subprocess.PIPE,
        timeout=80,
    )
    require(raw == decoded, "完整解码和缓存不符")
    src.check()


def replay(manifest, report, rgb, check, clip=None):
    case = _json(manifest)
    archive = _json(report)
    require(
        case["schema"] == archive["schema"] == SCHEMA
        and case["case"] == archive["case"]
        and digest(manifest) == archive["manifest_sha256"],
        "清单绑定失败",
    )
    node = archive["checks"][check]
    require(
        node["op"] == "cadence"
        and {"id": check, "op": "cadence", "args": node["args"]} in case["checks"],
        "找不到原测量条件",
    )
    d = node["result"]["tracking"]
    source = {"id": d["source"], "kind": d["kind"], "sha256": d["sha256"]}
    require(
        d["kind"] in ("video_clip", "camera_original")
        and source in archive["sources"]
        and any(all(row[k] == v for k, v in source.items()) for row in case["sources"]),
        "来源绑定失败",
    )
    require(
        node["args"] == {k: d[k] for k in ("box", "offsets", "dark_below", "source")},
        "取样条件被替换",
    )
    require(
        not rgb.is_symlink()
        and rgb.is_file()
        and rgb.stat().st_size <= MAX_FRAMES * FRAME_BYTES,
        "缓存大小或类型错误",
    )
    raw = rgb.read_bytes()
    if clip is not None:
        verify_decode(clip, d, raw)
    metrics, strips = measure(raw, node["result"])
    metrics.update(
        schema="frametrace.cg-screen-motion.v1",
        inputs={
            "manifest_sha256": archive["manifest_sha256"],
            "report_sha256": digest(report),
            "rgb_sha256": hashlib.sha256(raw).hexdigest(),
            "clip_sha256_from_archive": d["sha256"],
        },
        check=check,
        pending_from_archive=archive["pending"],
    )
    return {"motion.json": encode(metrics), "index.html": html(metrics, strips)}


def run(manifest, report, rgb, out, check, verify=False, *, clip=None):
    require(verify or clip is None, "附加视频只适用于复验")
    require(
        not out.is_symlink() and (out.is_dir() if verify else not out.exists()),
        "需要已有复验目录或未占用的输出路径",
    )
    data = replay(manifest, report, rgb, check, clip)
    if not verify:
        out.mkdir(mode=0o700)
    for name, payload in data.items():
        target = out / name
        if verify:
            require(
                not target.is_symlink()
                and target.is_file()
                and target.stat().st_size == len(payload)
                and target.read_bytes() == payload,
                "缓存证据复验不符",
            )
        else:
            with target.open("xb") as stream:
                stream.write(payload)
    return hashlib.sha256(data["motion.json"]).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["run", "verify"])
    for name in ("manifest", "report", "rgb", "out"):
        p.add_argument(name, type=Path)
    p.add_argument("--check", default="rotation")
    p.add_argument("--clip", type=Path, help="verify 时校验提供的片段及全部 RGB 字节")
    args = p.parse_args()
    try:
        root = storage_root()
        if root:
            require(
                args.out.parent.resolve(strict=True).is_relative_to(root / "projects"),
                "须使用项目盘 projects 下已有父目录",
            )
        print(
            run(
                args.manifest,
                args.report,
                args.rgb,
                args.out,
                args.check,
                args.action == "verify",
                clip=args.clip,
            )
        )
        if args.clip is not None:
            print(
                "源文件摘要、时基与全缓存逐字节复核相符。原速、设备身份和实测转速仍需见证。"
            )
    except (
        subprocess.SubprocessError,
        ValueError,
        TypeError,
        OSError,
        KeyError,
        IndexError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        p.exit(2, f"影像复核未完成 · {type(exc).__name__}\n")


if __name__ == "__main__":
    main()
