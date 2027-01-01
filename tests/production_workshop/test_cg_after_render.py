import fcntl
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from frametrace.fusion import CUTS
from tools import cg_after_render as ar
from tools.cg_pickups import inspect_cut


def test_wait_for_real_writer(tmp_path):
    path = tmp_path / "run.lock"
    with path.open("xb") as f, ThreadPoolExecutor(max_workers=1) as workers:
        fcntl.flock(f, fcntl.LOCK_EX)
        begin = threading.Event()

        def wait():
            begin.set()
            ar.wait_writer(tmp_path)

        task = workers.submit(wait)
        try:
            assert begin.wait(3)
            with pytest.raises(TimeoutError):
                task.result(0.08)
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)
        task.result(2)
    path.unlink()
    with pytest.raises(ValueError):
        ar.wait_writer(tmp_path)
    path.symlink_to(tmp_path / "other")
    with pytest.raises(ValueError):
        ar.wait_writer(tmp_path)


def test_edges_and_flags():
    items = [
        {
            "cut": n - 1,
            "edge": edge,
            "span": span,
            "original": {"flags": [], "native": {"review": False}},
        }
        for n in CUTS[1:]
        for edge, span in (("closing", [n - 3, n - 1]), ("opening", [n, n + 2]))
    ]
    doc = {"end": 1440, "cuts": items}
    assert ar.targets(doc) == []
    items[0]["original"]["native"]["review"] = True
    items[3]["original"]["flags"].append("flash")
    assert ar.targets(doc) == [items[0], items[3]]
    with pytest.raises(ValueError):
        ar.targets(doc | {"end": 1437})
    items.pop()
    with pytest.raises(ValueError):
        ar.targets(doc)


def test_opening():
    rows = [{"frame": f, "shutter": 0 if f == 241 else 0.36} for f in range(241, 244)]
    measured = [
        {"frame": f, "luma": f - 200, "motion": f, "flags": []} for f in range(241, 244)
    ]
    assert inspect_cut(rows, measured, 243, opening=True) == {
        "frame": 241,
        "luma": [41, 42],
        "motion": 242,
        "flags": [],
    }


@pytest.mark.parametrize("after", ["paused", "assembled", "PAUSE", "changed"])
def test_dependent_job_cannot_force_master(monkeypatch, tmp_path, after):
    q = tmp_path / "render" / "active"
    project = tmp_path / "projects" / "source"
    for d in (q, project):
        d.mkdir(parents=True)
    (project / "mix.wav").touch()
    out = project / "child"
    job = "a" * 64
    status = {"requested": 1440, "verified": 264, "state": "rendering", "job": job}
    ar.write(q / "status.json", status)
    monkeypatch.setattr(ar, "checked_volume", lambda: tmp_path)
    monkeypatch.setattr(ar, "guard", lambda *args: None)
    identity = {"runtime": "same"}
    monkeypatch.setattr(ar, "pin", lambda *args: identity.copy())
    monkeypatch.setattr(ar, "plan_for", lambda *args: {"job": job})
    monkeypatch.setattr(ar, "run", lambda *a: pytest.fail("started GPU"))

    def released(queue):
        assert queue == q
        assert ar.read(out / "state.json")["state"] == "waiting_for_producer"
        if after == "PAUSE":
            (out / "PAUSE").touch()
        if after == "changed":
            identity["runtime"] = "changed"
        ar.write(q / "status.json", status | {"state": after})

    monkeypatch.setattr(ar, "wait_writer", released)
    with pytest.raises((ValueError, InterruptedError)):
        ar.process(
            q, project, project / "mix.wav", Path("/local/blender"), out, job, True
        )
    result = ar.read(out / "state.json")
    assert result["state"] == "stopped" and not result["signed_off"]
    assert len(list(q.iterdir())) == 1


def test_catalog_ignores_measurements_still_requires_all_items(tmp_path):
    from frametrace.cg_board import DOCS, production_catalog

    for page in ("optics", "refine", "casting", "negative", "gates"):
        name = page + ".md"
        (tmp_path / name).write_text(
            (DOCS / name).read_text() + "\n\n| 240 | 480 | 70 | +498.67 | 0.232 |\n"
        )
    assert len(production_catalog(tmp_path)) == 100
    p = tmp_path / "refine.md"
    p.write_text(p.read_text().replace("23.20.0", "23.22.0"))
    with pytest.raises(ValueError):
        production_catalog(tmp_path)


@pytest.mark.parametrize("corrupt", [True, False])
def test_postflight_control_flow_uses_only_rechecked_edges(
    tmp_path, monkeypatch, corrupt
):
    # Exercise the coordinator, not Cycles or a production sign-off.
    q = tmp_path / "render" / "master"
    p = tmp_path / "projects" / "input"
    q.mkdir(parents=True)
    p.mkdir(parents=True)
    mix = p / "mix.wav"
    mix.touch()
    out = p / "trial"
    job = "1" * 64
    master = q / "assembly.mp4"
    master.write_bytes(b"mock master")
    ar.write(
        q / "status.json",
        {
            "job": job,
            "requested": 1440,
            "verified": 1440,
            "state": "assembled",
            "film": {"sha256": ar.sha(master)},
        },
    )
    cfg = {"job": job, "blend": "b", "preset": "uhd"}
    monkeypatch.setattr(ar, "guard", lambda *args: None)
    monkeypatch.setattr(ar, "pin", lambda *args: {"driver": "d"})
    monkeypatch.setattr(ar, "checked_volume", lambda: tmp_path)
    monkeypatch.setattr(ar, "plan_for", lambda *args: cfg)
    monkeypatch.setattr(ar, "prefix", lambda *args: ([None] * 1440, []))
    monkeypatch.setattr(ar, "audit", lambda *args: {"clip_list_sha256": ar.digest([])})
    todo = {240, 483}
    rendered = []

    def review(queue, project, dest, end, changes, both_sides):
        assert both_sides
        cuts = []
        for f in CUTS[1:]:
            for e, n in (("closing", f - 1), ("opening", f + 2)):
                item = {
                    "job": str(n),
                    "cut": f - 1,
                    "edge": e,
                    "span": [n - 2, n],
                    "original_sha256": "original",
                    "original": {"flags": [], "native": {"review": n in todo}},
                }
                if n in changes and not corrupt:
                    item["replacement"] = {"flags": []}
                cuts.append(item)
        return {"cuts": cuts, "timeline": "v2" if changes else "v1", "end": end}, [
            (master, str(n)) for n in range(3, 1441, 3)
        ]

    monkeypatch.setattr(ar, "review", review)
    monkeypatch.setattr(
        ar, "recipe", lambda s, p, b, t, a, z, l: {"job": str(z), "driver": "d"}
    )

    def run(folder, scene, blender, patch):
        folder.mkdir()
        ar.write(folder / "plan.json", patch)
        ar.write(folder / "status.json", {"state": "assembled"})
        rendered.append(int(patch["job"]))

    monkeypatch.setattr(ar, "run", run)
    monkeypatch.setattr(
        ar,
        "receipt",
        lambda folder, patch, frames: {
            "clip": {"sha256": patch["job"]},
            "source": frames,
        },
    )

    def assemble(chosen, output, end, sound):
        assert end == 1440 and len(chosen) == 480 and sound == mix
        path = output / "inspection-uhd.mp4"
        path.write_bytes(b"mock screening")
        return {"sha256": ar.sha(path)}

    monkeypatch.setattr(ar, "assemble", assemble)
    monkeypatch.setattr(ar, "check_sound", lambda *a: {})

    def decode(path, rows):
        assert rows[237:240] == [238, 239, 240] and rows[480:483] == [481, 482, 483]
        return [
            {"frame": n, "flags": ["manual"] if n == 7 else []} for n in range(1, 1441)
        ]

    monkeypatch.setattr(ar, "decode_conform", decode)
    if corrupt:
        with pytest.raises(ValueError, match="补片清单"):
            ar.process(q, p, mix, None, out, job, False)
        assert not (out / "inspection-uhd.mp4").exists()
    else:
        ar.process(q, p, mix, None, out, job, False)
        result = ar.read(out / "state.json")
        assert (
            result["state"] == "manual_review"
            and result["alerts"] == [7]
            and result["signed_off"] is False
        )
    assert rendered == [240, 483] and master.read_bytes() == b"mock master"
