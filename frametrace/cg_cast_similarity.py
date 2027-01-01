"""Screen review copies for re-encodings. No speaker embeddings or identity claims."""

from itertools import combinations
from math import sqrt, sumprod

from .advisor.cases_core import need
from .cg_cast_audio import _read, unpack
from .power_review.common import sha256
from .voice_checks.rights import RATE

MAX_LAG = RATE * 80 // 1000
THRESHOLD = 0.96


def _samples(wav):
    hz, channels, raw = unpack(wav)
    need(
        (hz, channels) == (RATE, 1) and len(raw) >= 2 * RATE // 4,
        "查重需至少 250 ms 的 48 kHz 单声道试听副本",
    )
    signal = _read(raw)
    energy = sumprod(signal, signal)
    need(energy > 0, "不能比较静音")
    return signal, energy, (len(signal), sha256(raw))


def _check(a, b):
    # Randomized ballot names must never alter the direction of the sparse search.
    reverse = a[2] > b[2]
    (left, e1, _), (right, e2, _) = (b, a) if reverse else (a, b)
    size = min(len(left), len(right))
    span = min(MAX_LAG, size // 5)
    # Locate delays cheaply on a decimated grid; check the best alignments
    # at sample resolution. No decimated score can itself block a ballot.
    stride = max(1, (size - 2 * span) // 257)
    anchor = left[span : size - span : stride]

    def rank(lag):
        chunk = right[span + lag : size - span + lag : stride]
        dot = abs(sumprod(anchor, chunk))
        return dot / sqrt(max(1, sumprod(chunk, chunk))), -abs(lag)

    step = 8
    coarse = sorted(range(-span, span + 1, step), key=rank, reverse=True)[:4]
    candidates = {0}
    for lag in coarse:
        nearby = range(max(-span, lag - step + 1), min(span, lag + step - 1) + 1)
        candidates.add(max(nearby, key=rank))

    def verify(lag):
        i, j = max(0, -lag), max(0, lag)
        count = min(len(left) - i, len(right) - j)
        # Denominator includes signal outside the overlap, penalizing dropped words.
        dot = sumprod(left[i : i + count], right[j : j + count])
        return abs(dot) / sqrt(e1 * e2), -abs(lag), lag, dot < 0

    similarity, _, lag, inverted = max(map(verify, candidates))
    return {
        "status": "compared",
        "near": similarity >= THRESHOLD,
        "abs_correlation": round(similarity, 6),
        "lag_samples": -lag if reverse else lag,
        "duration_gap_samples": abs(len(left) - len(right)),
        "inverted": inverted,
    }


def screen(files):
    """Pairwise on anonymous WAVs, ordered for reproducible coordinator reports."""
    parsed = {k: _samples(files[k]) for k in sorted(files)}
    return {
        "threshold": THRESHOLD,
        "max_lag_samples": MAX_LAG,
        "pairs": [
            {"pair": [x, y], **_check(parsed[x], parsed[y])}
            for x, y in combinations(parsed, 2)
        ],
    }
