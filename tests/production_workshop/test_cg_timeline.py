import json
import shutil
import subprocess
from copy import deepcopy

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from frametrace import cg_timeline as tl
from frametrace import receipts


def media():
    return {
        "streams": [{"time_base": "1/1000", "duration_ts": 300, "nb_frames": "6"}],
        "frames": [{"pts": n} for n in [0, 40, 100, 140, 200, 240]],
    }


def edit():
    view = {"camera": "motor", "layer": "beauty"}
    return [
        dict(view, start=1, title="总装", rate="1/2"),
        dict(view, start=4, title="倒放", source=5, rate="-1"),
        dict(view, start=6, title="末镜", rate="0"),
    ]


def plan():
    shots, mapped = tl.cuts(edit(), 6)
    return dict(
        tl.inspect_timing(media()),
        timeline="1" * 64,
        media="a" * 64,
        project="test",
        revision="R1",
        shots=shots,
        sources=mapped,
    )


def opinion():
    return {
        "schema": "ft-opinions/1",
        "reviewer": "unit",
        "timeline": "1" * 64,
        "media": "a" * 64,
        "signed_off": False,
        "notes": [
            {"frame": 2, "pts": 40, "source": 1, "opinion": "inspect", "text": "时序"}
        ],
    }


def test_variable_frames_and_split():
    data = plan()
    assert data["variable"] and data["uncertain"] == []
    assert data["sources"] == [1, 1, 2, 5, 4, 6]
    assert list(tl.render_ranges(data, 2)) == [[1, 2], [3, 3], [4, 5], [6, 6]]
    packet = media()
    packet["frames"][1]["duration"] = 17
    assert tl.inspect_timing(packet)["uncertain"] == [2]
    with pytest.raises(ValueError):
        tl.consolidate(dict(data, uncertain=[2]), [opinion()])


@pytest.mark.parametrize(
    "kind", ["missing", "duplicate", "first", "count", "last", "order"]
)
def test_non_decodable_timestamp(kind):
    packet = media()
    frames = packet["frames"]
    if kind == "missing":
        frames[2] = {}
    if kind == "duplicate":
        frames[1]["pts"] = 0
    if kind == "first":
        frames[0]["pts"] = 1
    if kind == "count":
        packet["streams"][0]["nb_frames"] = "2"
    if kind == "last":
        packet["streams"][0]["duration_ts"] = 230
    if kind == "order":
        frames.reverse()
    with pytest.raises(ValueError):
        tl.inspect_timing(packet)


@pytest.mark.parametrize(
    "change",
    [
        {"start": 1},
        {"rate": "1/0"},
        {"source": 1},
        {"source_limit": 4},
        {"source": True},
        {"start": 7},
    ],
)
def test_bad_cut(change):
    rows = edit()
    rows[1].update(change)
    with pytest.raises(ValueError):
        tl.cuts(rows, 6)


def test_planned_hold_only_same_shot():
    p = plan()
    records = [
        {
            "camera": "motor",
            "layer": "beauty",
            "frame": i + 1,
            "source": v,
            "pixel": str(v) * 64,
            "timeline": p["timeline"],
        }
        for i, v in enumerate(p["sources"])
    ]
    assert tl.validate_pixels(p, records) == [2]
    for n, override in [
        (1, {"pixel": "a" * 64}),
        (2, {"pixel": "1" * 64}),
        (4, {"layer": "aov"}),
        (5, {"timeline": "stale"}),
        (0, {"camera": "other"}),
        (5, {"source": 4}),
    ]:
        altered = deepcopy(records)
        altered[n].update(override)
        with pytest.raises(ValueError):
            tl.validate_pixels(p, altered)


def test_merge_preserves_disagreement():
    a, b = opinion(), opinion()
    b["reviewer"] = "fixture"
    b["notes"][0]["opinion"] = "repair"
    doc = tl.consolidate(plan(), [a, b, a])
    assert len(doc["notes"]) == 2 and doc["conflicts"] == [2] and not doc["signed_off"]
    assert doc == tl.consolidate(plan(), [b, a])


@pytest.mark.parametrize(
    "bad",
    [
        {"signed_off": True},
        {"media": "old"},
        {"timeline": "old"},
        {"frame": True},
        {"frame": 900},
        {"source": 5},
        {"pts": 0},
        {"opinion": "approve"},
    ],
)
def test_bad_note(bad):
    p = opinion()
    (p if set(p) & bad.keys() else p["notes"][0]).update(bad)
    with pytest.raises(ValueError):
        tl.consolidate(plan(), [p])


def test_detached_opinion_is_revocable(tmp_path, monkeypatch):
    import time

    sk = Ed25519PrivateKey.generate()
    p, op = plan(), opinion()
    now = int(time.time())
    key = {
        "id": "unit-key",
        "person": "unit",
        "public": sk.public_key().public_bytes_raw().hex(),
        "role": "reviewer",
        "org": "qa",
        "from": now - 500,
        "until": now + 86400 * 10,
        "enabled": True,
    }
    roster = tmp_path / "roster.json"

    def update():
        roster.write_text(
            json.dumps(
                {
                    "keys": [key],
                    "project": "test",
                    "organizations": {"reviewer": ["qa"]},
                }
            )
        )
        roster.chmod(0o600)

    update()
    monkeypatch.setenv("FT_TRUST_FILE", str(roster))
    env = receipts.sign(tl.request(p, op), "unit-key", sk, 1)
    assert tl.verify_packet(p, op, env, tmp_path / "case") == "unit"
    with pytest.raises(ValueError):
        tl.verify_packet(dict(p, revision="R2"), op, env, tmp_path / "case")
    key["enabled"] = False
    update()
    with pytest.raises(ValueError):
        tl.verify_packet(p, op, env, tmp_path / "case")


def test_vfr_real_decode(tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg")
    movie = tmp_path / "vfr.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=80x48:rate=25:duration=0.4",
            "-vf",
            "select='not(eq(n,2)+eq(n,6))'",
            "-fps_mode",
            "vfr",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-bf",
            "0",
            str(movie),
        ],
        check=True,
    )
    t = tl.build(movie, edit(), "demo", "v1")
    assert (
        t["variable"]
        and len(t["sources"]) == 8
        and t["edges"][2] * t["unit"][0] / t["unit"][1] == 0.12
    )
    assert t["timeline"] != tl.build(movie, edit(), "demo", "v2")["timeline"]
