"""Camera observations, protected regions and full supplied frame sequences."""

import io
import json
import math

from PIL import Image, ImageChops, ImageStat

from ..advisor.datafilm import (
    boolean,
    check,
    code,
    digest,
    film_invariants,
    film_shots,
    film_typography,
    fps,
    index,
    integer,
    num,
    rows,
    text,
)
from ..art_review.scene import PROVIDERS, SLOTS, grade
from ..power_review.common import artifact, binary, pixels, png, sha256


def cubic(v, t):
    a, b, c, d = rows(v, 4, 4)
    w = 1 - t
    return a * w**3 + 3 * b * t * w * w + 3 * c * t * t * w + d * t**3


def camera(d):
    check(len(rows(d["shots"], 1, 40)) <= 40, "拆分长片")
    continuity = film_shots({"shots": d["shots"]})
    facts = index(d["facts"])
    subject = code(d["subject"])
    issues = []
    cuts = []
    start = 0
    axis = None
    for shot in d["shots"]:
        k = shot["id"]
        check(code(shot["subject"]) == subject, "目标与主体不一致")
        fact = facts[code(shot["fact"])]
        check(
            boolean(fact["approved"])
            and code(fact["object"]) == subject
            and subject in shot["path"],
            "机位目标缺少已核对象依据",
        )
        check(
            shot["highlight"] == fact["field"]
            and text(shot["label"]) == text(fact["label"]),
            "标注未引用原字段",
        )
        control = shot["curve"]
        for dim in ("x", "y", "focal", "time"):
            for v in rows(control[dim], 4, 4):
                num(
                    v,
                    1 if dim == "focal" else -100000,
                    1000 if dim == "focal" else 100000,
                )
        clock = control["time"]
        check(
            clock[0] == 0 and clock[-1] == 1 and clock == sorted(clock),
            "时间曲线必须单调并覆盖全镜",
        )
        side = integer(shot["side"], -1, 1)
        check(side != 0, "必须给出轴线方向")
        if "axis_event" in shot:
            text(shot["axis_event"])
        if axis and axis != side and not shot.get("axis_event"):
            issues.append(k + " 未注明越轴动作")
        axis = side
        span = shot["frames"]

        def evaluate(local, clock=clock, span=span, control=control):
            t = cubic(clock, local / (span - 1))
            return [round(cubic(control[a], t), 5) for a in ("x", "y", "focal")]

        samples = [evaluate(i) for i in range(span)]
        obs = shot["landing"]
        delta = integer(obs["frame"]) - (start + span - 1)
        error = math.hypot(
            num(obs["x"], -100000) - samples[-1][0],
            num(obs["y"], -100000) - samples[-1][1],
        )
        if obs["subject"] != subject or abs(delta) > 1 or error > 2:
            issues.append(k + " 身份、落幅或帧差超限")
        cuts.append(
            {
                "id": k,
                "start": start,
                "end": start + span,
                "side": side,
                "curve": control,
                "asset": code(shot["asset"]),
                "fact": fact,
                "source": digest(shot),
                "path": samples,
                "frame_error": delta,
                "pixel_error": error,
            }
        )
        start += span
    sheet = {
        "schema": "camera/1",
        "fps": str(fps(d)),
        "subject": subject,
        "cuts": cuts,
        "continuity": continuity,
    }
    return {
        "issues": issues,
        "cuts": cuts,
        "revision": digest(sheet),
        "active": "proxy" if issues else "proposal",
        "artifacts": [
            artifact(
                "camera.json", "application/json", json.dumps(sheet, ensure_ascii=False)
            )
        ],
    }


def rect(box, image):
    a, b, c, d = rows(box, 4, 4)
    integer(a)
    integer(b)
    integer(c, a + 1, image.width)
    integer(d, b + 1, image.height)
    return (a, b, c, d)


def delta(a, b, lock, mask=None):
    diff = ImageChops.difference(a, b)
    if mask is not None:
        # Even alpha=1 is protected. Multiplying by the soft matte would
        # round small changes down to zero and miss single-channel defects.
        return diff, any(
            ImageChops.darker(channel, mask).getbbox() for channel in diff.split()
        )
    return diff, diff.crop(rect(lock, a)).getbbox() is not None


def layer_changes(diff, lock, mask):
    """Attribute a candidate delta even when the approved output reverts to base."""
    if mask is None:
        mask = Image.new("L", diff.size)
        mask.paste(255, lock)
    red, green, blue = diff.split()
    peak = ImageChops.lighter(red, ImageChops.lighter(green, blue))

    def region(select):
        band = ImageChops.darker(peak, mask.point(select))
        counts = band.histogram()
        return {
            "pixels": sum(counts[1:]),
            "bounds": band.getbbox(),
            "peak": band.getextrema()[1],
        }

    return {
        "opaque": region([0] * 255 + [255]),
        "edge": region([0] + [255] * 254 + [0]),
        "background": region([255] + [0] * 255),
    }


def layer_task(d, source):
    lock = rect(d["protect"], source)
    spec = [text(d["brief"]), sha256(png(source)), d["protect"]]
    mask = None
    if "mask" in d:
        with Image.open(
            io.BytesIO(binary(d["mask"], 3_000_000)), formats=["PNG"]
        ) as image:
            check(
                image.mode == "L" and image.size == source.size and image.n_frames == 1,
                "遮罩须为等大单帧灰度 PNG",
            )
            mask = image.copy()
        mask.info.clear()
        check(
            mask.getbbox() == lock and mask.getextrema()[1] == 255,
            "保护框须精确包含遮罩且存在不透明区",
        )
        spec.append(sha256(png(mask)))
    return digest(spec), lock, mask


def layers(d):
    source = pixels(binary(d["base"]))
    token, lock, mask = layer_task(d, source)
    typography = film_typography(d["copy"])
    issues = []
    candidates = {}
    diagnostics = {}
    mapping = {}
    ratings = {}
    cost = 0
    for k, r in index(d["candidates"], lo=0, hi=3).items():
        check(k in SLOTS and r["provider"] in PROVIDERS, "未知候选")
        mapping[k] = r["provider"]
        ratings[k] = r["ratings"]
        cost += integer(r["cents"])
        if not boolean(r["licensed"]) or r["task"] != token:
            issues.append(k + " 许可或任务不一致")
        if not r.get("image"):
            issues.append(k + " 缺少回片")
            continue
        im = pixels(binary(r["image"]), source.size)
        diff, changed = delta(source, im, d["protect"], mask)
        diagnostics[k] = layer_changes(diff, lock, mask)
        if changed or not diff.getbbox():
            issues.append(k + " 锁区改变或没有局改")
        candidates[k] = im
    if (
        len(set(mapping.values())) != 3
        or len({sha256(im.tobytes()) for im in candidates.values()}) != 3
    ):
        issues.append("三家独立回片未齐")
    if cost > integer(d["budget"]):
        issues.append("超出预算")
    winner = None
    if not issues:
        result = grade(ratings, mapping)
        issues.extend(result["issues"])
        winner = result["winner"]
    chosen = candidates.get(winner, source)
    diff, changed = delta(source, chosen, d["protect"], mask)
    # Remove the equipment from the background before exporting a separate locked layer.
    # Strip ancillary PNG metadata before exporting a new edition.
    chosen.info.clear()
    source.info.clear()
    background = chosen.copy()
    equipment = source.crop(lock)
    if mask is None:
        background.paste((17, 26, 37), lock)
    else:
        alpha = mask.crop(lock)
        equipment.paste(
            (0, 0, 0), (0, 0, *equipment.size), alpha.point([255] + [0] * 255)
        )
        equipment.putalpha(alpha)
        background.paste((17, 26, 37), lock, alpha.point([0] * 255 + [255]))
        composite = background.copy()
        composite.paste(equipment, lock, alpha)
        check(composite.tobytes() == chosen.tobytes(), "图层复合与回片不一致")
    assets = [
        artifact(name + ".png", "image/png", png(image))
        for name, image in (
            ("difference", diff),
            ("equipment", equipment),
            ("background", background),
            ("proof", chosen),
        )
    ]
    if mask is not None:
        assets.append(artifact("mask.png", "image/png", png(mask)))
        assets.append(
            artifact(
                "layers.json",
                "application/json",
                json.dumps(
                    {
                        "canvas": source.size,
                        "layers": [
                            {"file": "background.png", "xy": [0, 0]},
                            {
                                "file": "equipment.png",
                                "xy": lock[:2],
                                "alpha": "straight",
                            },
                        ],
                        "type_layers": ["wide.svg", "portrait.svg"],
                        "task": token,
                        "proof": sha256(png(chosen)),
                    }
                ),
            )
        )
    for mode in ("wide", "portrait"):
        svg = typography[mode]
        for tag in ("title", "data", "context"):
            svg = svg.replace("<text x=", f'<text id="{tag}" x=', 1)
        assets.append(artifact(mode + ".svg", "image/svg+xml", svg))
    return {
        "issues": issues,
        "active": winner or "base",
        "task": token,
        "cents": cost,
        "proof": sha256(png(chosen)),
        "protected_changed": changed,
        "candidate_changes": diagnostics,
        "placement": list(lock),
        "artifacts": assets,
        "warning": typography["review"],
    }


def grade_return(d):
    base = d["proxy"]
    fine = d["return"]
    check(fps(base) == fps(fine), "帧率不同")
    issues = []
    invariant = film_invariants({"proxy": base["objects"], "fine": fine["objects"]})
    if invariant["changes"]:
        issues.append("对象或授权改变")
    for key in ("angle", "audio", "camera", "first", "last"):
        if text(base[key]) != text(fine[key]):
            issues.append(key + " 不一致")
    if (
        fine["kind"] != "master"
        or fine["profile"] != text(d["target"])
        or not fine["transform"]
    ):
        issues.append("代理误用或色管不符")
    check(
        base["profile"] in ("HDR-PQ", "SDR-709")
        and d["target"] in ("HDR-PQ", "SDR-709"),
        "色管未定义",
    )
    a = pixels(binary(base["png"]))
    b = pixels(binary(fine["png"]), a.size)
    diff = ImageChops.difference(a, b)
    hits = []
    for name, box in d["locks"].items():
        if diff.crop(rect(box, a)).getbbox():
            hits.append(code(name))
    check(1 <= len(d["locks"]) <= 24, "缺少技术锁区")
    if hits:
        issues.append("保护区改变")
    errors = []
    for card in rows(d["chart"], 1, 48):
        actual = ImageStat.Stat(b.crop(rect(card["box"], b))).mean
        errors.append(
            max(
                abs(x - integer(y, 0, 255))
                for x, y in zip(actual, rows(card["rgb"], 3, 3))
            )
        )
    if max(errors) > num(d["tolerance"], 0, 255):
        issues.append("色卡偏差超限")
    return {
        "issues": issues,
        "hits": hits,
        "errors": errors,
        "changes": invariant["changes"],
        "active": "proxy" if issues else "review",
        "active_hash": sha256(binary(base["png"] if issues else fine["png"])),
        "artifacts": [artifact("proof-diff.png", "image/png", png(diff))],
    }


def inspect_frames(d):
    seq = rows(d["frames"], 1, 600)
    n = integer(d["count"], 1, 600)
    check(len(seq) <= n, "帧数多于时间轴")
    events = index(d["events"])
    windows = [
        (k, integer(r["start"], 0, n - 1), integer(r["end"], r["start"] + 1, n))
        for k, r in events.items()
    ]
    cuts = {integer(i, 0, n - 1) for i in rows(d["cuts"])}
    check(0 in cuts, "缺首镜")
    motion = boolean(d["motion"])
    target = pixels(binary(d["reference"]))
    check(target.width * target.height * n <= 60000000, "请分段检查")
    lock = rect(d["protect"], target)
    mask = target.crop(lock)
    heat = Image.new("RGB", mask.size)
    marks = []
    hashes = []
    for i in range(n):
        flags = []
        try:
            current = pixels(binary(seq[i]), target.size)
        except (ValueError, OSError, IndexError):
            flags.append("undecoded")
            h = None
        else:
            h = sha256(current.tobytes())
            diff = ImageChops.difference(mask, current.crop(lock))
            heat = ImageChops.lighter(heat, diff)
            if diff.getbbox():
                flags.append("occlusion")
            if max(v for _, v in current.getextrema()) <= 5:
                flags.append("black")
            if motion and i not in cuts and h == hashes[-1]:
                flags.append("freeze")
        hashes.append(h)
        if flags:
            marks.append(
                {
                    "frame": i,
                    "issues": flags,
                    "events": [k for k, a, b in windows if a <= i < b],
                }
            )
    pos = integer(d["position"], 0, n - 1)
    revisited = (
        sha256(pixels(binary(d["revisit"]), target.size).tobytes()) == hashes[pos]
    )
    issues = [f"{m['frame']} {'/'.join(m['issues'])}" for m in marks]
    if not revisited:
        issues.append("回看帧不一致")
    return {
        "issues": issues,
        "hits": marks,
        "position": pos,
        "revisited": revisited,
        "decoded": n - hashes.count(None),
        "count": n,
        "hashes": hashes,
        "artifacts": [artifact("occlusion.png", "image/png", png(heat))],
    }
