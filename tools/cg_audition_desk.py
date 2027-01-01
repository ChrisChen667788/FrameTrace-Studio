"""Package two counterbalanced offline choices plus an intact marked reference."""

import argparse
import hashlib
import json
import random
from pathlib import Path

from frametrace.cg_sound import RATE, SPF, asr_review, cues_of, digest


def read(path):
    return json.loads(path.read_text("utf-8"))


def inspect_take(folder, name):
    report = read(folder / "edit.json")
    receipt = read(folder / "asr.json")
    timed = name != "jimeng"
    source = digest(folder / "voice.wav")
    subtitle = digest(folder / "voice.srt")
    cues = cues_of((folder / "voice.srt").read_text("utf-8"))
    if not (
        report["provider"] == name
        and report["source"]
        and len(report["rows"]) == len(cues) == len(receipt["cues"]) == 12
        and source == report["audio"] == receipt["audio"]
        and subtitle == report["srt"] == receipt["srt"]
        and report["rate"] == RATE
        and report["fps"] == receipt["fps"] == 24
        and (not timed or report["length"] == RATE * 60)
    ):
        raise ValueError("配音、字幕和识别结果不属于同一版")
    checks = []
    prompts = []
    suffix = "音频由AI生成"
    for i, (row, asr, cue) in enumerate(
        zip(report["rows"], receipt["cues"], cues, strict=True), 1
    ):
        a, b, text = cue
        if not (
            row["id"] == asr["id"] == i
            and row["frames"] == [a, b]
            and 0 <= a < b
            and b * SPF <= report["length"]
            and row["text"] == text
            and digest(folder / f"{i:02d}.wav") == row["audio"]
        ):
            raise ValueError("逐句稿件、音频或句窗已变更")
        transcript = asr["transcript"]
        if not timed:
            if not (
                transcript.endswith(suffix)
                and row["trim"] == [0, 0]
                and row["tempo"] == 1
            ):
                raise ValueError("需复核平台语音标识")
            # Compare text only; never cut the audio or change the raw report.
            transcript = transcript.removesuffix(suffix)
        checks.append({"id": i, "observed": transcript})
        prompts.append({"id": i, "text": text})
    proof = asr_review(prompts, checks, ["球磨机", "矿团", "大齿圈", "阈值", "动量"])
    return report, proof, receipt["model"]


def schedule():
    # Six cues per A/B order, different assignments for each review copy.
    draws = [False, True] * 6
    random.SystemRandom().shuffle(draws)
    return draws


def build(root, out):
    private = out.parent / (out.name + "-private.json")
    if out.exists() or private.exists():
        raise FileExistsError(out)
    reports = {}
    proofs = {}
    models = set()
    original = None
    for name in ("minimax", "original", "jimeng"):
        r, proof, model = inspect_take(root / name, name)
        identity = (
            r["source"],
            [(item["id"], item["text"], item["source_frames"]) for item in r["rows"]],
        )
        if original is not None and identity != original:
            raise ValueError("候选来源、句号或稿件不统一")
        original = identity
        models.add(model)
        reports[name], proofs[name] = r, proof
    if len(models) != 1:
        raise ValueError("转写模型不一致")
    out.mkdir(parents=True, exist_ok=False)
    key = []
    view = []
    for i, swap in enumerate(schedule(), 1):
        names = ["minimax", "original"]
        if swap:
            names.reverse()
        order = dict(zip("ABJ", [*names, "jimeng"], strict=True))
        row = {"id": i, "text": reports["original"]["rows"][i - 1]["text"]}
        for label, name in order.items():
            part = reports[name]["rows"][i - 1]
            src = root / name / f"{i:02d}.wav"
            dst = out / f"{i:02d}{label}.wav"
            content = src.read_bytes()
            if hashlib.sha256(content).hexdigest() != part["audio"]:
                raise ValueError("复制前音源变更")
            dst.write_bytes(content)
            row[label] = part["audio"]
        key.append(order)
        view.append(row)
    form = hashlib.sha256(json.dumps(view, sort_keys=True).encode()).hexdigest()
    payload = json.dumps({"form": form, "lines": view}, ensure_ascii=False).replace(
        "<", "\\u003c"
    )
    page = Path(__file__).with_name("cg_audition_desk.html").read_text("utf-8")
    if page.count("__PAYLOAD__") != 1:
        raise ValueError("页面模板损坏")
    (out / "index.html").write_text(page.replace("__PAYLOAD__", payload), "utf-8")
    record = {
        "form": form,
        "order": key,
        "text_review": proofs,
        "text_only_suffix_excluded": "音频由AI生成",
        "source": reports["minimax"]["source"],
        "human_votes": 0,
        "signed_off": False,
    }
    with private.open("x", encoding="utf-8") as f:
        json.dump(record, f, ensure_ascii=False, indent=2)
    return form


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("out", type=Path)
    from tools.cg_audition_edit import check_work_paths

    args = cli.parse_args()
    check_work_paths(args.root, args.out)
    print(build(**vars(args)))
