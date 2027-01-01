from math import dist, tau

import pytest

from frametrace.fusion import (
    CUTS,
    LENGTH,
    SCALE,
    angle,
    gap,
    moment,
    particle_types,
    validate_pair,
    world,
)
from frametrace.mill_3d import simulate


@pytest.mark.parametrize("frame", [0, False, 1.0, 1441, -1, None])
def test_outside_timeline(frame):
    with pytest.raises(ValueError):
        moment(frame)


def test_stage_clock():
    ticks = []
    for j, start in enumerate(CUTS):
        values = [moment(f) for f in range(start, start + 240)]
        assert {x[0] for x in values} == {j}
        assert values[0][1] == 0 and values[-1][1] == 1
        if j in (2, 3, 4):
            track = [v[2] for v in values]
            assert track == sorted(set(track))
            assert (track[0], track[-1]) == [(0, 2458), (691, 3072), (1920, 6912)][
                j - 2
            ]
            ticks.extend(track)
        else:
            assert all(x[2] is None for x in values)
    assert len(set(ticks)) == 694
    assert len(ticks) == 720 and LENGTH == 1440
    # The same state has the same drum angle on either side of a replay.
    rate = 3.5 * tau / 60
    assert angle(481) == pytest.approx(20 * rate)
    assert angle(1201) - angle(1200) == pytest.approx(rate / 24)
    for f in range(481, 1201):
        assert angle(f) == pytest.approx(20 * rate + 2.25 * moment(f)[2] / 3840)


def test_capture_exact_ticks_types_and_order():
    ticks = {}
    ref = simulate(frames=2, capture=ticks.__setitem__)
    assert ref == simulate(frames=2)
    assert sorted(ticks) == list(range(161))
    assert isinstance(ticks[0], tuple)
    for frame, idx in zip(ref["frames"], [0, 160], strict=True):
        assert (
            tuple(tuple(p[k] for k in "xyz") for p in frame["particles"]) == ticks[idx]
        )
    assert particle_types(ref) == ("ore",) * 48 + ("steel",) * 6
    ref["frames"][1]["particles"].reverse()
    with pytest.raises(ValueError):
        particle_types(ref)


def test_scale_and_contact():
    assert world(0, 0, 0) == (0, 0, 3.35)
    assert world(1, 0, 0) == (0, SCALE, 3.35)
    assert dist(world(1, 2, 3), world(-2, 6, 3)) == pytest.approx(5 * SCALE)
    xyz = [(0, i, 0) for i in range(54)]
    radii = [0.501] * 54
    assert gap(xyz, radii) == pytest.approx(-0.002)
    for value in [0, -0.08, float("nan"), float("inf")]:
        radii[2] = value
        with pytest.raises(ValueError):
            gap(xyz, radii)
    with pytest.raises(ValueError):
        gap(xyz[:-1], [0.5] * 54)


def test_pair_means_same_cache_and_grid():
    d = {"source": "a", "radii": [1] * 54, "positions": [1] * 694}
    w = {
        "source_sha256": "a",
        "feedback": False,
        "fps": 24,
        "x": range(48),
        "z": range(24),
        "frames": range(45),
    }
    validate_pair("a", d, w)
    for patch in [
        {"feedback": True},
        {"fps": 25},
        {"frames": range(44)},
        {"x": []},
        {"source_sha256": "b"},
    ]:
        with pytest.raises(ValueError):
            validate_pair("a", d, w | patch)
    with pytest.raises(ValueError):
        validate_pair("a", d | {"source": "b"}, w)


def test_refuse_wrong_assembly_before_loading(tmp_path):
    from frametrace.fusion import sha
    from tools.fusion_pass import assemble

    master = tmp_path / "master.blend"
    master.write_bytes(b"test document")
    digest = sha(master)
    master.write_bytes(b"another revision")
    dest = tmp_path / "not-created"
    with pytest.raises(ValueError, match="摘要"):
        assemble(dest, master, digest, None, None, "blender")
    assert not dest.exists()


@pytest.mark.parametrize("fault", ["shift", "depth", "geometry", "variant"])
def test_evidence_tampering_is_blocked_before_visual_review(tmp_path, fault):
    import json

    from frametrace.fusion import sha
    from tools.fusion_review import combine

    evidence = tmp_path / "review"
    evidence.mkdir()
    geometry = evidence / "geometry.json"
    depth = evidence / "depth-1-1440.jsonl"
    geometry.write_bytes(b"{}")
    depth.write_bytes(b"not for signoff")
    qc = {
        "samples": [{"frame": i} for i in range(1, LENGTH + 1)],
        "evidence": {"geometry_sha256": sha(geometry), "depth_sha256": sha(depth)},
    }
    variant = tmp_path / "finish/review/geometry.json"
    variant.parent.mkdir(parents=True)
    variant.write_bytes(geometry.read_bytes())
    if fault == "shift":
        qc["samples"][300]["frame"] = 302
    else:
        {"depth": depth, "geometry": geometry, "variant": variant}[fault].write_bytes(
            b"mismatched"
        )
    (evidence / "fusion-qc.json").write_text(json.dumps(qc))
    with pytest.raises(
        ValueError, match="missing geometry|receipt mismatch|variant changed"
    ):
        combine(tmp_path, with_finish=True)
