"""Signal-domain warnings for mono narration patches. No speaker inference."""

from array import array
from math import log10, sqrt


def db(rms):
    return round(20 * log10(max(rms, 1) / 32768), 2)


def windows(pcm):
    # Nonoverlapping 10 ms blocks at the editorial sample rate.
    for i in range(0, len(pcm) - 479, 480):
        frame = pcm[i : i + 480]
        rms = sqrt(sum(x * x for x in frame) / 480)
        changes = sum((a < 0) != (b < 0) for a, b in zip(frame, frame[1:]))
        yield db(rms), changes / 479


def analyze(original, candidate):
    """Compare only samples aligned to the selected interval, never padded silence."""
    size = min(len(original), len(candidate)) // 2
    a = array("h", original[: size * 2])
    b = array("h", candidate[: size * 2])
    reports = []
    inputs = [list(windows(pcm)) for pcm in (a, b)]
    floors = []
    for blocks in inputs:
        quiet = sorted(level for level, _ in blocks if -90 < level <= -34)
        floors.append(quiet[len(quiet) // 5] if len(quiet) >= 5 else None)
    if None not in floors and abs(floors[0] - floors[1]) > 9:
        reports.append("低能量段底噪差超过 9 dB")
    edges = []
    for side, blocks in zip(("入点", "出点"), (inputs[1][:4], inputs[1][-4:])):
        if len(blocks) == 4 and all(
            -57 < level < -19 and zcr > 0.08 for level, zcr in blocks
        ):
            edges.append(side)
            reports.append(side + "附近持续高过零率，复听擦音或呼吸是否被切断")
    polarity = None
    if size >= 960:
        stride = max(1, size // 48000)
        x, y = a[::stride], b[::stride]
        ax, ay = sum(x) / len(x), sum(y) / len(y)
        sx, sy = sum((u - ax) ** 2 for u in x), sum((v - ay) ** 2 for v in y)
        if min(sx, sy) > 16**2 * len(x):
            polarity = round(
                sum((u - ax) * (v - ay) for u, v in zip(x, y)) / sqrt(sx * sy), 4
            )
            if polarity < -0.85:
                reports.append("补录与原声强负相关，请核对极性与交叠抵消")
    return dict(
        samples=size,
        noise_dbfs=floors,
        breath_risk=edges,
        correlation=polarity,
        warnings=reports,
    )
