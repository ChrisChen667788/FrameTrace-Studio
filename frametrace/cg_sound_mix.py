"""Offline 48 kHz stem assembly. Uses optional NumPy and local FFmpeg."""

import json
import math
import subprocess
import wave

from .cg_sound import RATE, SPF, cues_of, digest, place, select_takes, subtitles


def write_pcm(path, x):
    import numpy as np

    if (
        x.ndim != 2
        or x.shape[1] != 2
        or not len(x)
        or not np.isfinite(x).all()
        or np.max(np.abs(x)) >= 0.999
    ):
        raise ValueError("交付音轨无效或过载")
    with path.open("xb") as file, wave.open(file, "wb") as dst:
        dst.setparams((2, 2, RATE, 0, "NONE", "not compressed"))
        dst.writeframes(np.rint(x * 32767).astype("<i2").tobytes())


def read_pcm(path, n):
    import numpy as np

    with wave.open(str(path), "rb") as f:
        if (f.getnchannels(), f.getsampwidth(), f.getframerate(), f.getnframes()) != (
            2,
            2,
            RATE,
            n,
        ):
            raise ValueError("分轨声道、采样率或长度错误")
        raw = f.readframes(n)
        if len(raw) != n * 4:
            raise ValueError("不完整音轨")
    return np.frombuffer(raw, dtype="<i2").reshape(-1, 2)


def meter(samples):
    """Measure without writing the loudnorm filter's processed output."""
    data = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostdin",
            "-threads",
            "1",
            "-filter_threads",
            "1",
            "-f",
            "f32le",
            "-ar",
            str(RATE),
            "-ac",
            "2",
            "-i",
            "pipe:0",
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=8:print_format=json",
            "-f",
            "null",
            "-",
        ],
        input=samples.astype("<f4", copy=False).tobytes(),
        capture_output=True,
        check=True,
        timeout=90,
    )
    lines = data.stderr.decode().splitlines()
    values = json.JSONDecoder().raw_decode("\n".join(lines[lines.index("{") :]))[0]
    report = {k: float(values["input_" + k]) for k in ("i", "tp", "lra")}
    if not all(math.isfinite(x) for x in report.values()):
        raise ValueError("无法计量空白音轨")
    return report


def speech(path):
    import numpy as np

    ff = [
        "ffmpeg",
        "-nostdin",
        "-v",
        "error",
        "-threads",
        "1",
        "-filter_threads",
        "1",
        "-i",
        str(path),
        "-af",
        "highpass=f=74,equalizer=f=260:t=q:w=1:g=-1.2,equalizer=f=3400:t=q:w=1:g=1.1,aresample=48000",
        "-ac",
        "1",
        "-ar",
        str(RATE),
        "-f",
        "f32le",
        "-",
    ]
    signal = np.frombuffer(subprocess.check_output(ff, timeout=20), dtype="<f4")
    idx = np.flatnonzero(np.abs(signal) > 0.002)
    if not len(idx):
        raise ValueError("空白旁白")
    start = max(0, int(idx[0]) - 2400)
    end = min(len(signal), int(idx[-1]) + 3840)
    x = signal[start:end].copy()
    if len(x) < RATE * 0.25:
        raise ValueError("旁白过短")
    x[:360] *= np.linspace(0, 1, 360)
    x[-720:] *= np.linspace(1, 0, 720)
    power = float(np.sqrt(np.mean(x * x)))
    if not 0.001 < power < 0.6:
        raise ValueError("旁白幅度异常")
    x *= 0.082 / power
    return np.tanh(x * 2.4) / 2.4, {"trim_start": start, "trim_end": len(signal) - end}


def envelope(n, cues, depth=0.4):
    fades = duck_windows(n, cues, depth)
    import numpy as np

    gain = np.ones(n, dtype=np.float32)
    for left, a, b, right in fades:
        indexes = np.arange(left, right)
        shape = np.clip((indexes - a + 8640) / 8640, 0, 1) * np.clip(
            (b + 14400 - indexes) / 8640, 0, 1
        )
        gain[left:right] = np.minimum(gain[left:right], 1 - depth * shape)
    return gain


def duck_windows(n, cues, depth):
    if not 0 <= depth < 0.95:
        raise ValueError("避让深度越界")
    fades = []
    for a, b in cues:
        if not 0 <= a < b <= n:
            raise ValueError("片段越界")
        left = max(0, a - 8640)
        right = min(n, b + 14400)
        fades.append((left, a, b, right))
    return fades


def contacts(n, events):
    """Synthesize short impact transients only from supplied simulation events."""
    import numpy as np

    out = np.zeros((n, 2), dtype=np.float32)
    for event in events:
        at = event["sample"]
        power = event["energy"]
        if not 0 <= at < n or not 0 <= power or not math.isfinite(power):
            raise ValueError("事件位置或能量异常")
        rng = np.random.default_rng(event["event"])
        pan = event.get("pan", 0.0)
        if not -1 <= pan <= 1:
            raise ValueError("非法声像位置")
        t = np.arange(min(14400, n - at)) / RATE
        f = rng.uniform(150, 280)
        surface = np.sin(2 * np.pi * f * t) * np.exp(-t * 25) + 0.23 * np.sin(
            2 * np.pi * f * 4.35 * t
        ) * np.exp(-t * 36)
        attack = rng.standard_normal(len(t)) * 0.23 * np.exp(-t * 170)
        x = (
            (surface + attack)
            * np.clip(t / 0.0008, 0, 1)
            * min(0.055, 0.12 * math.sqrt(power))
        )
        out[at : at + len(x)] += x[:, None] * np.sqrt([1 - pan, 1 + pan])
    return out


def assemble(folder, script, base, retakes, plant, *, old_srt=None, events=None):
    import numpy as np

    takes = select_takes(script, base, retakes)
    samples = []
    for path, receipt in takes:
        x, details = speech(path)
        receipt.update(details)
        samples.append(x)
    cue_frames = place([len(x) for x in samples])
    n = len(script) * 120 * SPF
    voice = np.zeros((n, 2), dtype=np.float32)
    cuts = []
    for (start, end), x, (_, entry) in zip(cue_frames, samples, takes, strict=True):
        a = start * SPF
        b = a + len(x)
        cuts.append((a, b))
        voice[a:b] = x[:, None]
        entry.update(start_frame=start, end_frame=end, start_sample=a, end_sample=b)
    bed = read_pcm(plant, n).astype(np.float32) / 32767
    if old_srt:
        # Previous technical preview had -36% ducking and +100 ms subtitle tails.
        old = [
            (a * SPF, b * SPF - 4800) for a, b, _ in cues_of(old_srt.read_text("utf-8"))
        ]
        bed /= envelope(n, old, 0.36)[:, None]
    side = envelope(n, cuts)
    bed *= side[:, None]
    buses = {"narration": voice, "plant": bed}
    if events:
        buses["impacts"] = contacts(n, events) * side[:, None]
    target = -16.0
    total = sum(buses.values())
    measured = meter(total)
    gain = 10 ** (min(target - measured["i"], -2.0 - measured["tp"]) / 20)
    folder.mkdir(mode=0o700)
    text = [row["text"] for row in script]
    for suffix in ("srt", "vtt"):
        (folder / f"narration.{suffix}").write_text(
            subtitles(cue_frames, text, vtt=suffix == "vtt"), "utf-8"
        )
    for key, pcm in (buses | {"mix": total}).items():
        write_pcm(folder / f"{key}.wav", pcm * gain)
    receipt = {
        "fps": 24,
        "rate": RATE,
        "samples_per_channel": n,
        "gain": gain,
        "takes": [r for _, r in takes],
        "plant_input": digest(plant),
        "events": events or [],
        "stems": list(buses),
        "license": "unreviewed",
        "music": False,
    }
    (folder / "edit.json").write_text(
        json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    return receipt


def add_contacts(folder, physics, output):
    import numpy as np

    from .cg_sound import check_edit, manifest, replay

    edit = json.loads((folder / "edit.json").read_text("utf-8"))
    if edit["stems"] != ["narration", "plant"] or edit["events"]:
        raise ValueError("请用无碰撞事件的原始分轨")
    manifest(folder, edit["stems"])
    check_edit(edit, (folder / "narration.srt").read_text("utf-8"))
    source = replay(physics)
    check_edit(edit | source, (folder / "narration.srt").read_text("utf-8"), physics)
    n = edit["samples_per_channel"]
    windows = [(r["start_sample"], r["end_sample"]) for r in edit["takes"]]
    impacts = contacts(n, source["events"]) * envelope(n, windows)[:, None]
    impacts = 0.14 * np.tanh(impacts / 0.14)
    power = meter(impacts)
    impacts *= 10 ** (min(-28 - power["i"], -15 - power["tp"]) / 20)
    output.mkdir(mode=0o700)
    for name in ("narration.srt", "narration.vtt", "narration.wav", "plant.wav"):
        (output / name).write_bytes((folder / name).read_bytes())
    write_pcm(output / "impacts.wav", impacts)
    stems = ["narration", "plant", "impacts"]
    mix = sum(read_pcm(output / f"{k}.wav", n).astype("f") / 32767 for k in stems)
    write_pcm(output / "mix.wav", mix)
    audit = meter(read_pcm(output / "mix.wav", n).astype("f") / 32767)
    record = edit | source | {"stems": stems, "meter": audit}
    (output / "edit.json").write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", "utf-8"
    )
    return audit


def residual(min_delta, max_delta):
    delta = max(abs(min_delta), abs(max_delta))
    if delta > 1:
        raise ValueError("分轨无法重构母带")
    return delta


def gap_check(samples, windows):
    values = []
    previous = 0
    for a, b in windows:
        if not previous <= a < b <= len(samples) or any(samples[previous:a]):
            raise ValueError("句间漏音或错位")
        power = math.sqrt(sum(int(v) ** 2 for v in samples[a:b]) / (b - a)) / 32767
        if not 0.002 < power < 0.5:
            raise ValueError("句内静音或电平异常")
        values.append(round(20 * math.log10(power), 2))
        previous = b
    if not values or any(samples[previous:]):
        raise ValueError("尾部漏音")
    return values


def verify(folder, physics=None):
    import numpy as np

    from .cg_sound import check_edit, loudness, manifest

    edit = json.loads((folder / "edit.json").read_text("utf-8"))
    bundle = manifest(folder, edit["stems"])
    srt = (folder / "narration.srt").read_text("utf-8")
    cues = check_edit(edit, srt, physics)
    target = subtitles([(a, b) for a, b, _ in cues], [t for _, _, t in cues], vtt=True)
    if (folder / "narration.vtt").read_text("utf-8") != target:
        raise ValueError("两种字幕内容不一致")
    n = edit["samples_per_channel"]
    tracks = {k: read_pcm(folder / f"{k}.wav", n) for k in [*edit["stems"], "mix"]}
    if bool(edit["events"]) != ("impacts" in tracks):
        raise ValueError("拟音分轨缺失或多余")
    if not np.array_equal(tracks["narration"][:, 0], tracks["narration"][:, 1]):
        raise ValueError("旁白偏离中央声像")
    if any(
        not x.any() or np.max(x) >= 32766 or np.min(x) <= -32766
        for x in tracks.values()
    ):
        raise ValueError("分轨静音或削波")
    peak = 0
    for i in range(0, n, RATE):
        sl = slice(i, i + RATE)
        stems = sum(tracks[k][sl].astype("i4") for k in edit["stems"])
        difference = tracks["mix"][sl] - stems
        peak = max(peak, residual(int(difference.min()), int(difference.max())))
    voice = tracks["narration"][:, 0]
    db = gap_check(voice, [(r["start_sample"], r["end_sample"]) for r in edit["takes"]])
    power = meter(tracks["mix"].astype("f") / 32767)
    loudness(power)
    return {
        "schema": "frametrace.cg-sound.v1",
        "manifest": bundle,
        "loudness": power,
        "peak_error_lsb": peak,
        "speech_dbfs": db,
        "samples_per_channel": n,
        "events": len(edit["events"]),
        "seconds": n / RATE,
    }
