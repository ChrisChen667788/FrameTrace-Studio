import json
import shutil
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from contextlib import closing
from copy import deepcopy

import pytest
from PIL import Image

from frametrace.media_next import examples, run
from frametrace.media_next.audio import _diagnostic
from frametrace.media_next.build import Staging
from frametrace.media_next.examples import b64, plate
from frametrace.media_next.pilot import Queue
from frametrace.media_next.source import rebuild
from frametrace.power_review.common import binary, png, sha256

HAS = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
ffmpeg = pytest.mark.skipif(not HAS, reason="requires local ffmpeg and ffprobe")


def go(n, data, expected="review"):
    before = deepcopy(data)
    out = run(n, data)
    assert before == data and out["state"] == expected and out["scope"]
    assert not out["independent_acceptance"]
    json.dumps(out, allow_nan=False)
    return out


def test_61_increment():
    d = examples()[61]
    out = go(61, d)
    assert len(out["cuts"][0]["path"]) == 24
    d["shots"][0]["curve"]["time"][1] = 0.6
    assert go(61, d)["cuts"][0]["path"][12] != out["cuts"][0]["path"][12]


def test_61_negative():
    d = examples()[61]
    d["shots"][1]["landing"]["x"] += 2.001
    assert go(61, d, "blocked")["issues"]


def test_61_rollback():
    d = examples()[61]
    d["shots"][1]["side"] = -1
    assert go(61, d, "blocked")["active"] == "proxy"
    d["shots"][1]["axis_event"] = "绕过泵体"
    go(61, d)


def test_T054_unapproved_field_or_mismatched_annotation():
    d = examples()[61]
    d["shots"][0]["label"] = "错误标签"
    with pytest.raises(ValueError):
        run(61, d)
    d = examples()[61]
    d["facts"][0]["approved"] = False
    with pytest.raises(ValueError):
        run(61, d)


def test_T147_reopen_sheet_independent_of_editor():
    spec = go(61, examples()[61])
    file = json.loads(binary(spec["artifacts"][0]["base64"]))
    assert file["schema"] == "camera/1"
    first, last = file["cuts"]
    assert (
        first["end"] == last["start"] and first["path"][-1][:2] == last["path"][0][:2]
    )
    assert first["asset"] == "pump.v2" and len(first["source"]) == 64


def test_62_increment():
    d = examples()[62]
    for n in range(30):
        for brand in ("Green", "Blue"):
            d["copy"].update(title=brand + " <A&B>", metric=f"{n} 组")
            out = go(62, d)
            assert not out["protected_changed"] and out["active"] == "C"
            for f in out["artifacts"][-2:]:
                svg = ET.fromstring(binary(f["base64"]))
                assert svg[1].text == brand + " <A&B>" and svg[2].text == f"{n} 组"
                assert all(
                    int(t.attrib["textLength"]) <= int(svg.attrib["width"]) * 0.82 + 1
                    for t in list(svg)[1:]
                )


def test_62_negative():
    d = examples()[62]
    d["copy"]["metric"] = "过长" * 35
    with pytest.raises(ValueError):
        run(62, d)
    for key, value in (
        ("task", "mismatch"),
        ("licensed", False),
        ("cents", 99),
        ("provider", "seedream"),
    ):
        d = examples()[62]
        d["candidates"][0][key] = value
        assert go(62, d, "blocked")["active"] == "base"


def test_62_rollback():
    for fault in ("tie", "missing", "lock"):
        d = examples()[62]
        a, b, c = d["candidates"]
        if fault == "tie":
            b["ratings"] = c["ratings"]
        elif fault == "missing":
            d["candidates"].pop()
        else:
            a["image"] = b64(png(Image.new("RGB", (48, 27))))
        assert go(62, d, "blocked")["proof"] == sha256(plate(0))


def test_63_increment():
    d = examples()[63]
    original = d["batches"][0]
    d["batches"] = []
    for i in range(6):
        batch = deepcopy(original)
        batch["cues"] = []
        batch["assets"]["takes"] = []
        for j in range(5):
            k = f"L{i}_{j}"
            cue = dict(
                original["cues"][0],
                id=k,
                start=240000 * j,
                end=240000 * (j + 1),
                original=k + "a",
                candidates=[k + "b"],
                choose=k + ("a" if j % 2 else "b"),
            )
            batch["cues"].append(cue)
            for suffix, take in zip("ab", original["assets"]["takes"]):
                batch["assets"]["takes"].append(dict(take, line=k, id=k + suffix))
                d["timing"][k + suffix] = {
                    "granularity": "word",
                    "marks": [{"label": "信号", "start": 0, "end": 1200}],
                }
            d["en"][k] = "Diagnostic"
        d["batches"].append(batch)
    del d["en"]["L1"]
    out = go(63, d)
    assert out["samples"] == 150 * 48000 and len(out["changed"]) == 18
    assert all((r["before"] == r["after"]) == r["fallback"] for r in out["manifest"])


def test_63_negative():
    d = examples()[63]
    d["batches"][0]["assets"]["grants"][0]["revoked"] = True
    with pytest.raises(ValueError):
        run(63, d)
    d = examples()[63]
    d["timing"]["T1"]["granularity"] = "word"
    with pytest.raises(ValueError):
        run(63, d)


def test_63_rollback():
    d = examples()[63]
    out = go(63, d)
    assert out["before"] != out["after"]
    d["batches"][0]["cues"][0]["choose"] = "T0"
    assert go(63, d)["after"] == out["before"]


def test_64_increment():
    d = examples()[64]
    for fps, target in (("24", 12), ("30", 15), ("30000/1001", 15)):
        d["fps"] = fps
        d["words"][0]["action"] = target
        d["words"][1]["action"] = target * 3
        out = go(64, d)
        assert out["p95_ms"] < 3 and out["proposal"][0]["nearest"] == target


def test_64_negative():
    d = examples()[64]
    d["words"][1]["event"] = "open"
    with pytest.raises(ValueError):
        run(64, d)
    d = examples()[64]
    d["words"][1]["native"] = 10
    with pytest.raises(ValueError):
        run(64, d)


def test_64_rollback():
    d = examples()[64]
    d["words"][0].update(correction=34100, reviewer="test")
    out = go(64, d, "blocked")
    assert out["active"] == "original" and out["listen"] == ["w1"]


def test_65_increment():
    out = go(65, examples()[65])
    assert len(out["frames"]) == 12 and out["missing"] == []


def test_65_negative():
    d = examples()[65]
    for n in d["nodes"]:
        n["limits"]["vram_free_mb"] = 200
    assert go(65, d, "blocked")["events"] == []
    d["nodes"][0]["limits"]["free_bytes"] = -1
    with pytest.raises(ValueError):
        run(65, d)


def test_65_rollback():
    d = examples()[65]
    d["nodes"][1]["readonly"] = True
    out = go(65, d, "blocked")
    assert out["missing"] == list(range(2, 12)) and out["available_checkpoints"] == 2


def test_T123_cost_lock_and_preflight():
    d = examples()[65]
    d["budget_micros"] = 59
    out = go(65, d, "blocked")
    assert out["max_micros"] == 60 and not out["frames"]
    d.update(budget_micros=60, locked=True)
    assert go(65, d, "blocked")["issues"] == ["修订锁定"]


def test_T124_cancel_expire_restart_and_duplicate(tmp_path):
    path = tmp_path / "test.db"
    with closing(sqlite3.connect(path)) as db:
        q = Queue(db)
        q.begin("x", 2)
        a = q.lease("x", 0, "a", 0, 2)
        assert q.finish("x", 0, a, 1, plate(0))
        b = q.lease("x", 1, "b", 0, 2)
        q.cancel("x")
        assert not q.finish("x", 1, b, 1, plate(1))
    with closing(sqlite3.connect(path)) as db:
        q = Queue(db)
        q.resume("x")
        assert q.snapshot("x") == {0: sha256(plate(0))}
        stale = q.lease("x", 1, "a", 1, 2)
        assert not q.lease("x", 1, "b", 2, 2)
        new = q.lease("x", 1, "b", 3, 2)
        assert not q.finish("x", 1, stale, 3, plate(2))
        assert q.finish("x", 1, new, 3, plate(1))
        assert not q.finish("x", 1, new, 3, plate(2))
        assert q.snapshot("x")[1] == sha256(plate(1))


def test_T128_failure_metering():
    out = go(65, examples()[65])
    assert out["machine_seconds"] > out["failed_seconds"] > 0
    assert out["operator_minutes"] is out["actual_charge"] is None
    assert (
        sum(
            4 if k == "node-a" else 5
            for _, k, status in out["events"]
            if status == "complete"
        )
        == out["completed_micros"]
    )


def test_T152_same_frames_after_worker_loss():
    d = examples()[65]
    failover = go(65, d)
    assert [2, "node-a", "injected_disconnect"] in failover["events"]
    del d["nodes"][0]["disconnect"]
    assert go(65, d)["frames"] == failover["frames"]


def test_66_increment():
    assert go(66, examples()[66])["errors"] == [0]


def test_66_negative():
    d = examples()[66]
    d["return"]["transform"] = ""
    assert go(66, d, "blocked")["issues"]
    d = examples()[66]
    d["chart"][0]["rgb"][0] += 2
    assert go(66, d, "blocked")["errors"] == [2]


def test_66_rollback():
    d = examples()[66]
    d["return"]["kind"] = "proxy"
    assert go(66, d, "blocked")["active_hash"] == sha256(plate(0))


def test_T173_endpoints_and_timing():
    for key in ("first", "last", "camera", "audio", "angle"):
        d = examples()[66]
        d["return"][key] = "drift"
        assert go(66, d, "blocked")["active"] == "proxy"
    d = examples()[66]
    d["return"]["fps"] = "30"
    with pytest.raises(ValueError):
        run(66, d)


def test_T176_device_and_value_rollback():
    d = examples()[66]
    d["return"]["objects"][0]["value"] = 53
    d["return"]["png"] = b64(png(Image.new("RGB", (48, 27))))
    out = go(66, d, "blocked")
    assert out["hits"] == ["equipment"] and out["changes"][0]["field"] == "value"
    assert out["active_hash"] == sha256(plate(0))


def test_67_increment():
    d = examples()[67]
    for field, affected in (
        ("line", ["voice", "captions"]),
        ("font", ["captions"]),
        ("mask", ["model", "camera"]),
        ("engine", ["model", "camera"]),
        ("words", ["voice", "captions"]),
    ):
        d["after"] = deepcopy(d["before"])
        d["after"][0][field] = "delta"
        out = go(67, d)
        assert (
            out["changed"] == {"C001": affected}
            and out["reused"] == ["C002"]
            and out["cold_matches"]
        )


def test_67_negative():
    d = examples()[67]
    del d["after"][1]["mask"]
    with pytest.raises(ValueError):
        run(67, d)


def test_67_rollback():
    d = examples()[67]
    d["locks"] = ["C001"]
    out = go(67, d, "blocked")
    assert out["before"] == out["revision"]


def test_T013_late_quarantine_and_separate_staging(tmp_path):
    with closing(sqlite3.connect(tmp_path / "jobs.db")) as db:
        store = Staging(db)
        for k, p in (("preview", 0), ("master", 1)):
            store.start(k, "v1")
            assert store.stage(k, "v1", plate(p))
            store.publish(k, "v1", sha256(plate(p)))
        store.start("master", "v2")
        assert not store.stage("master", "v1", plate(2))
        assert db.execute("SELECT body FROM late").fetchone()[0] == plate(2)
        assert store.read("master") == plate(1) and store.read("preview") == plate(0)


def test_T090_four_layer_read_write_matrix():
    for layer, field in (
        ("model", "mask"),
        ("camera", "window"),
        ("voice", "audio"),
        ("knowledge", "fact"),
    ):
        for mode in ("read", "write"):
            d = examples()[67]
            d["after"] = deepcopy(d["before"])
            d["after"][0][field] = "delta"
            d["rights"][layer][mode] = ["admin"]
            out = go(67, d, "blocked")
            assert out["revision"] == out["before"]
            if mode == "read":
                assert layer not in out["active"]["C001"]


def test_68_increment():
    d = examples()[68]
    assert go(68, d)["decoded"] == 6
    for i in range(6):
        data = deepcopy(d)
        data["frames"][i] = b64(png(Image.new("RGB", (48, 27))))
        out = go(68, data, "blocked")
        assert out["hits"][0]["frame"] == i
        assert out["hits"][0]["issues"] == ["occlusion", "black"]


def test_68_negative():
    d = examples()[68]
    d["frames"][1] = d["frames"][0]
    d["frames"].pop()
    out = go(68, d, "blocked")
    assert out["decoded"] == 5 and out["hits"][0]["issues"] == ["freeze"]


def test_68_rollback():
    d = examples()[68]
    d["revisit"] = d["frames"][1]
    assert not go(68, d, "blocked")["revisited"]
    d["revisit"] = d["frames"][0]
    assert go(68, d)["revisited"]


@ffmpeg
def test_69_increment():
    out = go(69, examples()[69])
    assert (
        out["decoded_frames"] == 24
        and abs(float(out["measurement"]["lufs"]) + 26) < 1
        and out["measurement"]["tail_ms"] == 0
    )


@ffmpeg
def test_69_negative():
    d = examples()[69]
    d["contract"].update(
        frames=23,
        channels=1,
        width=54,
        height=96,
        lufs=-16,
        dbtp=-30,
        codec="hevc",
        silent=True,
    )
    assert {
        "frames",
        "channels",
        "width",
        "height",
        "loudness",
        "true_peak",
        "codec",
        "audio",
    } <= set(go(69, d, "blocked")["issues"])


@ffmpeg
def test_69_rollback():
    d = examples()[69]
    d["contract"]["fps"] = "30000/1001"
    assert go(69, d, "blocked")["active"] == "previous"


@ffmpeg
def test_T167_return_file_header_truncation_and_decode():
    d = examples()[69]
    raw = _diagnostic()
    for sample in (raw[: len(raw) // 2], b"not valid", raw[8:]):
        with pytest.raises(ValueError):
            run(69, dict(d, file=b64(sample)))
    assert go(69, dict(d, file=b64(raw)))["hash"] == sha256(raw)


@ffmpeg
def test_70_increment(tmp_path):
    out = go(70, examples()[70], "draft")
    raw = binary(out["artifacts"][0]["base64"])
    path = tmp_path / "source.zip"
    path.write_bytes(raw)
    assert sha256(rebuild(raw)["C001"]) == out["rebuilt"]["C001"]
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "frametrace.media_next.restore",
            str(path),
            "--output",
            str(tmp_path / "out"),
        ],
        check=True,
    )
    assert (tmp_path / "out" / "C001.svg").read_bytes() == rebuild(raw)["C001"]


@ffmpeg
def test_70_negative():
    d = examples()[70]
    del d["shots"][0]["native"]
    assert "C001/native.bin 缺失" in go(70, d, "blocked")["issues"]
    d = examples()[70]
    d["draft"] = False
    with pytest.raises(ValueError):
        run(70, d)


@ffmpeg
def test_70_rollback():
    d = examples()[70]
    d["shots"][0]["caption"] = "错版"
    out = go(70, d, "blocked")
    assert out["active"] == "v1" and out["artifacts"] == []


@ffmpeg
def test_T016_interrupted_publish_keeps_draft_and_old_master(tmp_path):
    db_path = tmp_path / "revisions.db"
    raw = _diagnostic()
    with closing(sqlite3.connect(db_path)) as db:
        st = Staging(db)
        st.start("master", "v1")
        st.stage("master", "v1", raw)
        st.publish("master", "v1", sha256(raw))
        st.start("master", "v2")
        st.stage("master", "v2", plate(1))
    # Simulate abrupt process loss with an open publish transaction.
    code = "import sqlite3,os,sys; db=sqlite3.connect(sys.argv[1]); db.execute(\"UPDATE refs SET current='v2'\"); os._exit(45)"
    assert (
        subprocess.run(
            [sys.executable, "-B", "-c", code, str(db_path)], check=False
        ).returncode
        == 45
    )
    with closing(sqlite3.connect(db_path)) as db:
        st = Staging(db)
        assert st.read("master", "v2") == plate(1)
        assert (
            go(69, dict(examples()[69], file=b64(st.read("master"))))["decoded_frames"]
            == 24
        )


def test_same_frame_reassignment_also_offline():
    d = examples()[65]
    d["nodes"][1]["disconnect"] = 2
    out = go(65, d, "blocked")
    assert out["events"][-2:] == [
        [2, "node-a", "injected_disconnect"],
        [2, "node-b", "injected_disconnect"],
    ]
    assert out["missing"] == list(range(2, 12))


def test_equal_opportunity_for_every_brand():
    for i in range(3):
        d = examples()[62]
        card = d["candidates"][i]
        card["ratings"] = {k: 100 for k in card["ratings"]}
        assert go(62, d)["active"] == card["id"]
        del card["image"]
        assert go(62, d, "blocked")["active"] == "base"


def test_65_corrupt_checkpoint_needs_rerender():
    with closing(sqlite3.connect(":memory:")) as db:
        q = Queue(db)
        q.begin("x", 1)
        token = q.lease("x", 0, "node", 0, 1)
        assert q.finish("x", 0, token, 0, plate(0))
        db.execute("UPDATE work SET body=?", (plate(1),))
        assert not q.snapshot("x")
        replacement = q.lease("x", 0, "node", 1, 1)
        assert q.finish("x", 0, replacement, 1, plate(0))
        assert q.snapshot("x") == {0: sha256(plate(0))}
