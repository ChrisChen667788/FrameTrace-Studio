import pytest
from frametrace.studio_ops import v411 as m
import math, struct


def test_loudness():
    signal = b"".join(
        struct.pack("<h", round(4800 * math.sin(i * 0.1))) for i in range(48000)
    )
    r = m.inspect(signal, -16, -2)
    assert -24 < r["input_i"] < -13 and r["input_tp"] < 0
    with pytest.raises(ValueError):
        m.inspect(bytes(len(signal)), -16, -2)
