"""Mandarin offline takes. Optional NumPy, ONNX Runtime, Misaki and Pypinyin."""

import argparse
import hashlib
import json
import re
import time
import wave
from pathlib import Path

PRESETS = (
    "zf_xiaobei",
    "zf_xiaoni",
    "zf_xiaoxiao",
    "zf_xiaoyi",
    "zm_yunjian",
    "zm_yunxi",
    "zm_yunxia",
    "zm_yunyang",
)


def digest(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def script(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 120:
        raise ValueError("稿件数量异常")
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"id", "text", "pinyin"}:
            raise ValueError("稿件只接受编号、文本和读音")
        i, text, py = row["id"], row["text"], row["pinyin"]
        if type(i) is not int or i < 1 or i in seen:
            raise ValueError("编号无效或重复")
        seen.add(i)
        if not isinstance(text, str) or not re.fullmatch(
            r"[一-鿿，。！？、]{1,80}", text
        ):
            raise ValueError("本通道需要数字已展开的中文稿")
        if not isinstance(py, str) or len(py) > 800:
            raise ValueError("读音无效")
        spoken = [p for p in py.split() if p not in {"/", ".", ",", "!", "?"}]
        if (
            not spoken
            or len(spoken) != len(re.findall("[一-鿿]", text))
            or not all(re.fullmatch("[a-zvü]+[1-5]", p) for p in spoken)
        ):
            raise ValueError(f"第 {i} 句音节数或声调不合规")
        if re.findall("[.,!?]", py) != re.findall(
            "[.,!?]", text.translate(str.maketrans("，。！？、", ",.!?,"))
        ):
            raise ValueError(f"第 {i} 句停顿与标点不符")
    return rows


def phones(pinyin):
    from misaki.transcription import pinyin_to_ipa

    symbols = {"˧˩˧": "↓", "˧˥": "↗", "˥˩": "↘", "˥": "→", "ɻ̩": "ɨ", "ɹ̩": "ɨ", "̯": ""}
    out = []
    for part in pinyin.split():
        if part == "/":
            out.append(" ")
        elif part in {".", ",", "!", "?"}:
            out.append(part + " ")
        else:
            sound = "".join(pinyin_to_ipa(part)[0])
            for src, dst in symbols.items():
                sound = sound.replace(src, dst)
            out.append(sound)
    return "".join(out).strip()


def synth(rows, model, presets, vocab, voice, dest, speed=1.0):
    rows = script(rows)
    if voice not in PRESETS or not 0.75 <= speed <= 1.25:
        raise ValueError("仅允许内置普通话声线及有限语速")
    import numpy as np
    import onnxruntime as ort

    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 1
    opts.inter_op_num_threads = 1
    opts.enable_cpu_mem_arena = False
    opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
    opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
    session = ort.InferenceSession(
        str(model), sess_options=opts, providers=["CPUExecutionProvider"]
    )
    if session.get_providers() != ["CPUExecutionProvider"]:
        raise ValueError("仅允许 CPU 执行")
    token = (
        "input_ids"
        if "input_ids" in {x.name for x in session.get_inputs()}
        else "tokens"
    )
    vocabulary = json.loads(vocab.read_text("utf-8"))["vocab"]
    with np.load(presets, allow_pickle=False) as data:
        styles = data[voice]
    if (
        styles.ndim != 3
        or styles.shape[1:] != (1, 256)
        or not np.isfinite(styles).all()
    ):
        raise ValueError("声线表损坏")
    recipe = {
        "model": digest(model),
        "presets": digest(presets),
        "vocab": digest(vocab),
        "voice": voice,
        "rate": 24000,
        "speed": speed,
        "runtime": ort.__version__,
        "provider": "CPUExecutionProvider",
        "distribution": "unreviewed",
    }
    dest.mkdir(mode=0o700)
    for row in rows:
        then = time.monotonic()
        ps = phones(row["pinyin"])
        if (
            not 1 <= len(ps) <= min(510, len(styles))
            or not set(ps) <= vocabulary.keys()
        ):
            raise ValueError(f"第 {row['id']} 句超长或含词表外音素")
        inputs = {
            token: np.array([[0, *[vocabulary[c] for c in ps], 0]], dtype=np.int64),
            "style": styles[len(ps) - 1].astype(np.float32),
            "speed": np.array([speed], dtype=np.float32),
        }
        x = np.ravel(session.run(None, inputs)[0])
        if (
            not 2400 <= len(x) <= 24 * 24000
            or not np.isfinite(x).all()
            or abs(x).max() < 1e-4
        ):
            raise ValueError("推理结果异常")
        path = dest / f"{row['id']:03d}.wav"
        scale = min(1, 0.96 / float(abs(x).max()))
        with wave.open(str(path), "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            stream.writeframes(np.rint(x * (32767 * scale)).astype("<i2").tobytes())
        receipt = (
            recipe
            | row
            | {"phones": ps, "sha256": digest(path), "gain": scale, "samples": len(x)}
        )
        path.with_suffix(".json").write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", "utf-8"
        )
        print(row["id"], len(x) / 24000, round(time.monotonic() - then, 2), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("script", "model", "presets", "vocab", "output"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--voice", required=True, choices=PRESETS)
    parser.add_argument("--speed", type=float, default=1.0)
    parser.add_argument("--only", type=int, nargs="+")
    args = parser.parse_args()
    rows = script(json.loads(args.script.read_text("utf-8")))
    if args.only:
        rows = [row for row in rows if row["id"] in args.only]
        if len(rows) != len(args.only):
            parser.error("补录编号重复或缺失")
    synth(
        rows, args.model, args.presets, args.vocab, args.voice, args.output, args.speed
    )


if __name__ == "__main__":
    main()
