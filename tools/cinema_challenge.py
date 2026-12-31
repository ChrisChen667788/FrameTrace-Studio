"""Five fixed low-resolution interventions on one trusted rotor copy, not acceptance tests."""

import argparse
import json
import shutil
from pathlib import Path

from PIL import Image, ImageChops, ImageFilter, ImageStat

from frametrace.cinema_vision import prompt, review
from tools.direct_scene import save
from tools.render_assembly import run_local
from tools.render_scene import digest

WORKER = Path(__file__).resolve().with_name("blender_cinema_challenge.py")
# A prediction on the reference can have a real cause. It is not a labelled negative.
EXPECT = {
    "control": None,
    "geometry": "penetration",
    "material": "plastic",
    "composition": "defocus",
    "lighting": "blown",
}


def _load(path):
    with Image.open(path, formats=["PNG"]) as im:
        if im.mode != "RGB" or im.size != (640, 360) or im.n_frames != 1:
            raise ValueError("挑战图尺寸或格式不符")
        return im.copy()


def _measure(image, baseline):
    y = image.convert("L")
    bright = sum(y.histogram()[245:])
    edge = y.filter(ImageFilter.FIND_EDGES).crop((1, 1, 639, 359))
    diff = ImageChops.difference(image, baseline).convert("L")
    return {
        "luma_mean": round(ImageStat.Stat(y).mean[0], 4),
        "white_fraction": round(bright / (640 * 360), 6),
        "edge_mean": round(ImageStat.Stat(edge).mean[0], 4),
        "changed_fraction": round(sum(diff.histogram()[24:]) / (640 * 360), 6),
    }


def _verify(case, proof, measured, control):
    if case == "control":
        return not proof and measured["changed_fraction"] == 0
    if measured["changed_fraction"] < 0.015:
        return False
    if case == "geometry":
        x1, y1, x2, y2 = proof["bounds_2d"]
        return (
            proof["triangle_pairs"] > 0
            and proof["blade_faces"] > 0
            and x2 > x1
            and y2 > y1
        )
    if case == "material":
        return proof["before"] > 0.8 and proof["after"] == 0
    if case == "composition":
        return (
            proof["after"] < proof["before"] * 0.15
            and measured["edge_mean"] < control["edge_mean"] * 0.75
        )
    if case == "lighting":
        return (
            proof["after"] - proof["before"] > 7
            and measured["white_fraction"] > control["white_fraction"] + 0.2
        )
    return False


def render(source, root, blender="blender"):
    binary = shutil.which(blender)
    if (
        not binary
        or source.is_symlink()
        or not source.is_file()
        or source.suffix != ".blend"
    ):
        raise ValueError("需要 Blender 和可信本地原生转子工程")
    root = root.absolute()
    root.mkdir(mode=0o700)
    source_hash = digest(source)
    save(
        root / "protocol.json",
        {
            "schema": "frametrace.cinema-challenge.v1",
            "source": source_hash,
            "expected": EXPECT,
            "frame": 24,
            "samples": 4,
            "width": 640,
            "height": 360,
            "backend": "METAL",
            "prompt": prompt("rotor"),
            "worker": digest(WORKER),
            "scope": "diagnostics_only",
        },
    )
    records = {}
    for case in EXPECT:
        target = root / case
        target.mkdir(mode=0o700)
        run_local(
            [
                binary,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                source.absolute(),
                "--python-exit-code",
                "1",
                "-P",
                WORKER,
                "--",
                target,
            ],
            target,
            "render.log",
        )
        proof = json.loads((target / "evidence.json").read_bytes())
        path = target / "frame.png"
        image = _load(path)
        if case == "control":
            baseline = image
            control = _measure(image, baseline)
        measures = _measure(image, baseline)
        if (
            proof["case"] != case
            or proof["frame"] != 24
            or proof["samples"] != 4
            or proof["device"] != "GPU"
            or not _verify(case, proof["proof"], measures, control)
        ):
            raise ValueError(f"挑战图条件不成立 {case}，不进入模型计分")
        records[case] = {
            "sha256": digest(path),
            "evidence": proof,
            "measurements": measures,
        }
    if digest(source) != source_hash:
        raise ValueError("源工程发生变化")
    save(root / "verified.json", records)
    return records


def score(reports):
    """Score exact label, not localization, and record if control had the same label."""
    if set(reports) != set(EXPECT):
        raise ValueError("不能缺项计分")
    rows = {}
    for case, expected in EXPECT.items():
        doc = reports[case]
        ok = doc is not None
        labels = [box["label"] for box in doc["frames"][0]["boxes"]] if ok else []
        rows[case] = {
            "expected": expected,
            "observed": labels,
            "valid": ok,
            "decision": doc["proposal"]["decision"] if ok else "inspect",
            "hit": expected in labels if case != "control" else None,
        }
    hits = [row for row in rows.values() if row["hit"]]
    control = rows["control"]
    return {
        "scope": "single_frame_label_only",
        "cases": rows,
        "valid": sum(row["valid"] for row in rows.values()),
        "hits": len(hits),
        "interventions": len(EXPECT) - 1,
        "new_hits_vs_control": sum(
            row["expected"] not in control["observed"] for row in hits
        )
        if control["valid"]
        else None,
    }


def examine(root, model):
    protocol = json.loads((root / "protocol.json").read_bytes())
    records = json.loads((root / "verified.json").read_bytes())
    if (
        set(records) != set(EXPECT)
        or protocol["prompt"] != prompt("rotor")
        or protocol["expected"] != EXPECT
        or protocol["worker"] != digest(WORKER)
    ):
        raise ValueError("请重新核对挑战原始清单")
    for case in EXPECT:
        frame = root / case / "frame.png"
        if frame.is_symlink() or digest(frame) != records[case]["sha256"]:
            raise ValueError("挑战试片发生变化")
    # Exclusively reserve the protocol before sending any local requests.
    save(
        root / "trial.json",
        {
            "protocol_sha256": digest(root / "protocol.json"),
            "evidence_sha256": digest(root / "verified.json"),
            "policy": "one_attempt_per_frame_including_control",
        },
    )
    reports = {}
    for case in EXPECT:
        target = root / case
        try:
            result = review("rotor", [target / "frame.png"], ollama=model)
        except ValueError:
            # Invalid results must remain in the denominator. No retry or model switch.
            save(target / "failure.json", {"status": "unusable_response"})
            reports[case] = None
            continue
        if result["frames"][0]["sha256"] != records[case]["sha256"]:
            raise ValueError("审片输入与试片内容不一致")
        save(target / "review.json", result)
        reports[case] = result
    result = score(reports)
    save(root / "results.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description="可信转子副本低分辨率局部故障挑战")
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--ollama", help="显式启用本机已安装视觉模型")
    args = parser.parse_args()
    render(args.source, args.output, args.blender)
    if args.ollama:
        print(json.dumps(examine(args.output, args.ollama), ensure_ascii=False))


if __name__ == "__main__":
    main()
