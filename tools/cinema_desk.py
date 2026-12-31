"""Pack a private offline screening desk, without copying client photos or credentials."""

import argparse
import json
import shutil
from pathlib import Path

from frametrace.cinema_vision import review
from tools.cinema_pass import FRAMES, encode
from tools.direct_scene import save
from tools.render_assembly import validate_image
from tools.render_scene import _read, digest

SHOTS = {
    "drum": (
        "球磨机 · 厂房",
        "从驱动端横移，观察筒壁的磨痕和高窗背光。沿用整机展示转速。",
    ),
    "wet": (
        "湿磨 · 计算截面",
        "独立算例，观察冲击、破碎和液面变化。尺寸和转速与前一镜不同，不能推算现场产量。",
    ),
    "rotor": ("汽轮机 · 叶列", "拆检展示。沿转子推进，查看叶缘反光和焦点变化。"),
}


def _artifact(root, shot, *, still=False):
    """Bind physical frames to the saved project and requested render preset."""
    count = FRAMES[shot]
    width = 3840 if still else 1920
    selected = [count // 2] if still else list(range(1, count + 1))
    proof = json.loads(_read(root, "cinema-check.json"))
    task = json.loads(_read(root, "task.json"))
    info = json.loads(_read(root, "manifest.json", 2**20))
    scene = root / "scene.blend"
    if (
        task["shot"] != shot
        or proof["shot"] != shot
        or proof["width"] != width
        or task["width"] != width
        or task["frames"] != count
        or proof["frames"] != count
        or task["selected"] != selected
        or proof["task"] != digest(root / "task.json")
        or scene.is_symlink()
        or not scene.is_file()
        or proof["scene"] != digest(scene)
        or info["scene"] != proof["scene"]
        or len(info["frames"]) != len(selected)
    ):
        raise ValueError("定帧或动画的复开记录、任务与渲染工程不符")
    if not still and not 0 <= proof["peak_quarter_frame_rad"] < 0.08:
        raise ValueError("需先复核快门区间内的相机转动")
    frames = [root / "frames" / f"{i:04d}.png" for i in selected]
    for f, record in zip(frames, info["frames"], strict=True):
        if (
            f.is_symlink()
            or not f.is_file()
            or validate_image(f, width)[1]["sha256"] != record["sha256"]
        ):
            raise ValueError("定帧或动画源帧缺失或已替换")
    return frames, proof, info.get("source")


def take(root, shot):
    count = FRAMES[shot]
    frames, proof, _ = _artifact(root, shot)
    points = (1, count // 2, count)
    images = [frames[i - 1] for i in points]
    report = json.loads(_read(root, "vision.json"))
    mode = report["receipt"]["mode"]
    model = "未调用视觉模型"
    if mode == "manifest":
        if review(shot, images) != report:
            raise ValueError("预览图已替换")
    else:
        review(shot, images, replay=root / "vision.json")
        model = report["receipt"].get("model", "离线回放")
    return frames, report, model, proof


def hero(root, name, dest, source, cache=None):
    folder = root / name
    (image,), proof, parent = _artifact(folder, name, still=True)
    if parent != source:
        raise ValueError("4K 定帧与动画的来源工程不同")
    if name == "wet":
        data = _read(folder, "cache.json", 32 * 1024**2)
        # Whitespace and key order can vary across independent renders.
        if digest(folder / "cache.json") != proof["cache"] or json.loads(data) != cache:
            raise ValueError("4K 定帧与动画的湿磨计算不符")
    shutil.copyfile(image, dest / "hero.png")
    return f"{name}/hero.png"


def previous_frame(previous, name, source):
    """Require the actual comparison frame from the verified process master."""
    kind = {"drum": "mill", "wet": "charge", "rotor": "turbine"}[name]
    folder = previous / ("charge" if name == "wet" else name) / "master"
    image = folder / "frames/0049.png"
    proof = json.loads(_read(folder, "reopened.json"))
    verified = json.loads(_read(folder, "verified.json"))
    clip = json.loads(_read(folder, "clip.json"))
    if (
        proof["shot"] != kind
        or proof["scene"] != verified["scene"]
        or (name != "wet" and source != verified["scene"])
        or verified["clip"] != clip["sha256"]
        or len(clip["samples"]) != 96
        or image.is_symlink()
        or not image.is_file()
        or validate_image(image, 1280)[1]["sha256"] != clip["samples"][48]["sha256"]
    ):
        raise ValueError("旧版对照图与已复核的工艺母版不一致")
    return image


def write_desk(dest, sources, previous, heroes=None):
    dest.mkdir(mode=0o700)
    frames = []
    shots = []
    models = []
    for name, (title, desc) in SHOTS.items():
        root = sources[name]
        seq, report, model, proof = take(root, name)
        parent = json.loads(_read(root, "manifest.json", 2**20))["source"]
        old = previous_frame(previous, name, parent)
        models.append(model)
        section = dest / name
        section.mkdir(mode=0o700)
        for file in (
            "cinema-check.json",
            "task.json",
            "scene.blend",
            "vision.json",
            "manifest.json",
        ):
            shutil.copyfile(root / file, section / file)
        if name == "wet":
            cache = _read(root, "cache.json", 32 * 1024**2)
            if proof["cache"] != digest(root / "cache.json"):
                raise ValueError("湿磨计算数据已改变")
            (section / "cache.json").write_bytes(cache)
            data = json.loads(cache)
            stats = data["particles"]["stats"] | data["fluid"]["stats"]
            events = []
            for event, projection in zip(
                data["particles"]["events"], proof["wet"]["projected"], strict=True
            ):
                if event["parent"] != projection["parent"]:
                    raise ValueError("破碎事件投影不符")
                events.append(event | {"centres": projection["centres"]})
        samples = []
        for row, index in zip(
            report["frames"], (1, len(seq) // 2, len(seq)), strict=True
        ):
            source = seq[index - 1]
            shutil.copyfile(source, section / source.name)
            samples.append(
                {
                    "frame": index,
                    "image": f"{name}/{source.name}",
                    "boxes": row.get("boxes", []),
                    "pixel_checks": row.get("pixel_checks", []),
                }
            )
        shutil.copyfile(old, section / "before.png")
        shots.append(
            {
                "id": name,
                "hero": hero(
                    heroes, name, section, parent, data if name == "wet" else None
                )
                if heroes
                else None,
                "title": title,
                "desc": desc,
                "start": len(frames),
                "count": len(seq),
                "before": f"{name}/before.png",
                "blend": f"{name}/scene.blend",
                "samples": samples,
            }
        )
        frames.extend(seq)
    qc = encode(frames, dest / "film.mp4", cuts=[s["start"] + 1 for s in shots])
    save(dest / "qc.json", qc)
    bundle = {
        "movie": "film.mp4",
        "mae": qc["max_mae"],
        "model": " · ".join(dict.fromkeys(models)),
        "shots": shots,
        "stats": stats,
        "events": events,
    }
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    text = json.dumps(bundle, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    (dest / "审片台.html").write_text(
        template.replace("__CINEMA_DATA__", text), encoding="utf-8"
    )
    return {k: qc[k] for k in ("width", "height", "frames", "max_mae", "warnings")}


def main():
    p = argparse.ArgumentParser(description="从 3 个精修正片目录打包本地对照页")
    p.add_argument("output", type=Path)
    p.add_argument(
        "--previous",
        type=Path,
        required=True,
        help="含上轮 drum、charge、rotor 的工艺总目录",
    )
    p.add_argument(
        "--heroes", type=Path, help="可选，包含 drum、wet、rotor 三个 4K 定帧目录"
    )
    for shot in SHOTS:
        p.add_argument("--" + shot, type=Path, required=True)
    a = p.parse_args()
    print(write_desk(a.output, {k: getattr(a, k) for k in SHOTS}, a.previous, a.heroes))


if __name__ == "__main__":
    main()
