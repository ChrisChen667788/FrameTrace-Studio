"""Exercise dependency propagation, media facts and bounded local speech retry."""

import shutil
import subprocess
from copy import deepcopy

import pytest
from PIL import Image

from frametrace import media
from frametrace.advisor.datafilm import ACTIONS
from frametrace.advisor.media_edges import workflow
from frametrace.advisor.runner import resolve


def graph(folder):
    spec = {"mime": "image/png", "color": "srgb", "fps": "24/1", "first": 0, "stop": 1}
    nodes = []
    for name in ["A", "B", "C"]:
        Image.new("RGB", (8, 8), (ord(name), 40, 50)).save(folder / (name + ".png"))
        nodes.append(
            {"id": name, "recipe": "a" * 64, "inputs": [], "media": spec.copy()}
        )
    nodes[-1]["inputs"] = [{"$from": "A", "expect": spec.copy()}]
    return nodes


def test_resume_independent_branches_and_exact_rate(tmp_path):
    nodes = graph(tmp_path)
    initial = workflow(nodes, folder=tmp_path, record=True)
    assert not workflow(nodes, initial, tmp_path)["execute"]
    nodes[0]["media"]["fps"] = "48/2"
    assert not workflow(nodes, initial, tmp_path)["execute"]
    nodes[0]["recipe"] = "c" * 64
    out = workflow(nodes, initial, tmp_path)
    assert out["execute"] == ["A", "C"] and out["nodes"]["C"]["parents_changed"] == [
        "A"
    ]
    assert out["orders"] == 0 and not out["signed_off"]
    assert out["nodes"]["A"]["reason"] == "recipe_or_edge_changed"
    nodes[0]["recipe"] = "a" * 64
    (tmp_path / "A.png").write_bytes(b"broken")
    assert (
        workflow(nodes, initial, tmp_path)["nodes"]["A"]["reason"] == "digest_mismatch"
    )
    with pytest.raises(ValueError):
        workflow(nodes, folder=tmp_path, record=True)


@pytest.mark.parametrize(
    "bad", ["cycle", "format", "color", "timing", "duplicate", "boolean"]
)
def test_reject_before_artifact_lookup(tmp_path, bad):
    nodes = graph(tmp_path)
    if bad == "cycle":
        nodes.reverse()
    if bad == "format":
        nodes[0]["media"]["mime"] = "video/mp4"
    if bad == "color":
        nodes[0]["media"]["color"] = "linear"
    if bad == "timing":
        nodes[0]["media"]["fps"] = "24000/1001"
    if bad == "duplicate":
        nodes[1]["id"] = "a"
    if bad == "boolean":
        nodes[0]["media"]["first"] = False
    with pytest.raises(ValueError):
        workflow(nodes)


def test_runner_refuses_unbound_or_incompatible_edge(tmp_path):
    node = graph(tmp_path)[-1]["inputs"][0]
    result = {"sha256": "b" * 64, "media": node["expect"].copy()}
    assert resolve(node, {"A": result}) == result
    result["media"]["color"] = "linear"
    with pytest.raises(ValueError):
        resolve(node, {"A": result})


def test_video_requires_real_timing(tmp_path):
    if not all(shutil.which(t) for t in ("ffmpeg", "ffprobe")):
        pytest.skip("ffmpeg")
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=96x48:rate=24",
            "-frames:v",
            "8",
            "-c:v",
            "libx264",
            "-threads",
            "1",
            "-colorspace",
            "bt709",
            str(tmp_path / "A.mp4"),
        ],
        check=True,
    )
    spec = {"mime": "video/mp4", "color": "bt709", "fps": "24/1", "first": 0, "stop": 8}
    items = [{"id": "A", "media": spec, "inputs": [], "recipe": "a" * 64}]
    proof = workflow(items, folder=tmp_path, record=True)
    assert workflow(items, proof, tmp_path)["execute"] == []
    for k, v in [("stop", 9), ("color", "bt2020"), ("fps", "24000/1001")]:
        items[0]["media"] = dict(spec, **{k: v})
        with pytest.raises(ValueError):
            workflow(items, folder=tmp_path, record=True)


def test_why_layer_and_lock():
    task = ACTIONS["film_redo"]
    data = deepcopy(task["example"])
    s = data["shots"][0]
    s["before"].update(font="font1", mask="m1", subtitle_timing="t1")
    s["after"].update(font="font2", mask="m2", subtitle_timing="t1")
    s["locks"] = ["labels"]
    r = task["run"](data)
    assert r["execute"] == []
    p = r["plans"][0]
    assert p["reasons"]["review"] == ["captions", "font", "mask"]
    assert "visual" not in p["rebuild"]


def test_corrupt_cache_reason_and_retry_window(tmp_path, monkeypatch):
    f = tmp_path / "speech.pcm"
    assert media._cache_state(f) == "missing_payload"
    media._store(b"ok", f)
    assert media._cache_state(f) == "hit"
    f.write_bytes(b"broken")
    assert media._cache_state(f) == "digest_mismatch"
    calls = []

    def timed(shot, cache, speak, why):
        calls.append(shot["id"])
        if len(calls) != 2:
            raise subprocess.TimeoutExpired("local", 1)
        return [(1, 2, "test")], bytes(media.FRAME_BYTES * 72), False, True

    monkeypatch.setattr(media, "_audio", timed)
    shots = [{"id": s} for s in ["S01", "S02", "S03"]]
    trace, reason = media._voice_plan(shots, tmp_path)
    assert reason == "TimeoutExpired"
    assert trace["S01"]["retry"] and trace["S01"]["timing"][1] == media.FRAME_BYTES * 72
    assert trace["S02"]["failed"] and calls == ["S01", "S01", "S02"]
