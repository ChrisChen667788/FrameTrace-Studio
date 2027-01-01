"""Synthetic negative fixtures for dispatch integrity. No Blender or customer signoff."""

import zipfile

import pytest

from frametrace import cg_leases as leases
from frametrace.cg_render import digest, read, write
from frametrace.fusion import sha
from tools import cg_dispatch as d
from tools import cg_peer, cg_peer_kit


@pytest.fixture
def task(tmp_path, monkeypatch):
    tmp_path = tmp_path.resolve()
    monkeypatch.setattr(d, "guard", lambda *_: None)
    project = tmp_path / "project"
    for name, rel in d.SOURCES.items():
        p = project / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name)
    plan = {
        "schema": 3,
        "driver": sha(d.DRIVER),
        "fusion": sha(d.FUSION),
        "parent": "f" * 64,
        "width": 320,
        "ranges": [[240, 240]],
        "denoise": False,
        "samples": 2,
        **{k: sha(project / r) for k, r in d.SOURCES.items()},
    }
    q = tmp_path / "host"
    leases.initialize(q, plan | {"job": digest(plan)})
    src = tmp_path / "source"
    item = d.checkout(q, project, "one", src, 3600)
    return q, src, item["pin"]


@pytest.mark.parametrize(
    "pairs",
    [
        [],
        [[True, True]],
        [[0, 0]],
        [[240, 241]],
        [[240, 240], [240, 240]],
        [[241, 241], [240, 240]],
        [[1441, 1441]],
    ],
)
def test_bad_manifest(task, pairs):
    _, src, pin = task
    spec, _ = d.unpack(src, pin)
    spec.pop("job")
    spec["ranges"] = pairs
    with pytest.raises(ValueError):
        d.validate(spec | {"job": digest(spec)})


def test_read_only_kit(task, monkeypatch):
    q, src, pin = task
    monkeypatch.setattr(cg_peer_kit, "guard", lambda *_: None)
    (src / "unrelated.private").write_text("omit")
    kit = q.parent / "bundle.zip"
    cg_peer_kit.build(src, pin, kit)
    dest = q.parent / "unpacked"
    with zipfile.ZipFile(kit) as z:
        assert set(z.namelist()) == set(cg_peer.FILES) | {
            "README.txt",
            "bundle.json",
            "run.command",
            "run.cmd",
        }
        z.extractall(dest)
    assert cg_peer.check(dest) == read(src / "ticket.json")
    (dest / "tools/cg_peer.py").write_text("changed")
    with pytest.raises(ValueError):
        cg_peer.check(dest)
    with pytest.raises(FileExistsError):
        cg_peer_kit.build(src, pin, kit)


def test_untrusted_input_and_bypass(task):
    q, src, pin = task
    _spec, t = d.unpack(src, pin)
    with pytest.raises(ValueError):
        d.unpack(src, "e" * 64)
    (src / d.SOURCES["map"]).write_text("changed")
    with pytest.raises(ValueError):
        d.run_frame(src, pin, src.parent / "dest")
    p = q / "incoming" / (t["token"] + ".bin")
    p.write_text("not a receipt")
    with pytest.raises(ValueError, match="cg_dispatch"):
        leases.receive(q, t["worker"], t["token"], sha(p))
    assert not leases.status(q, True)["received"]


@pytest.fixture
def result(task):
    np = pytest.importorskip("numpy")
    exr = pytest.importorskip("OpenEXR", minversion="3.5")
    q, src, pin = task
    spec, t = d.unpack(src, pin)
    dst = q.parent / "reply"
    base = dst / "native"
    base.mkdir(parents=True)
    job, _ = d.cg_archive.plan(src, dst, spec["blend"], 240, 240, 320, 2, 10**10)
    write(base / "input.json", job)
    p = base / "0240.exr"
    with exr.File(
        {
            "colorInteropID": "lin_rec709_scene",
            "Frame": "240",
            "Camera": "Camera floor",
            "cycles.ViewLayer.samples": "2",
            "compression": exr.ZIP_COMPRESSION,
        },
        {"RGBA": np.ones((180, 320, 4), dtype=np.float32)},
    ) as x:
        x.write(str(p))
    info = {
        "job": job["id"],
        "camera": "floor",
        "frame": 240,
        "samples": 2,
        "engine": "CYCLES",
        "device": "CPU",
        "shutter": 0.0,
        "blender": "fixture",
        "native": sha(p),
    }
    write(base / "0240.json", info)
    reply = {
        "ticket": t,
        "pin": pin,
        "native": d.inspect_native(base, spec, t),
        "seconds": 1.23,
    }
    write(dst / "response.json", reply)
    return dst, digest(reply)


def test_offline_late_review_never_enrolls(task, result):
    q, src, pin = task
    dst, key = result
    d.manage(q, src, pin)
    assert not d.audit(src, pin, dst, key, q.parent)["enrolled"]
    with pytest.raises(ValueError, match="Expired"):
        d.accept(q, dst, key)
    assert leases.status(q, True)["available"] == 1


def test_import_and_tamper(task, result):
    q, src, pin = task
    dst, key = result
    one = d.accept(q, dst, key)
    assert not one["signed_off"] and not one["repeated"]
    assert d.accept(q, dst, key)["repeated"]
    assert leases.status(q, True)["rechecked"] == 1
    assert one["pixel"] == d.audit(src, pin, dst, key, q.parent)["pixel"]
    next(q.glob("frame-*/archive/0240.exr")).write_bytes(b"")
    with pytest.raises(ValueError):
        leases.status(q, True)
    with pytest.raises(ValueError):
        d.accept(q, dst, key)


def test_retry_before_database_commit(task, result, monkeypatch):
    q, _, _ = task
    dst, key = result

    def fail(*a):
        raise OSError("interrupted")

    with monkeypatch.context() as m:
        m.setattr(leases, "_artifact", fail)
        with pytest.raises(OSError, match="interrupted"):
            d.accept(q, dst, key)
    assert leases.status(q)["received"] == 0
    assert not d.accept(q, dst, key)["repeated"]
    assert leases.status(q, True)["received"] == 1


@pytest.mark.parametrize(
    ("k", "v"),
    [
        ("engine", "EEVEE"),
        ("device", "GPU"),
        ("frame", 241),
        ("camera", "motor"),
        ("samples", 1),
        ("shutter", 0.36),
    ],
)
def test_changed_metadata(task, result, k, v):
    q, _, _ = task
    dst, _ = result
    p = dst / "native/0240.json"
    write(p, read(p) | {k: v})
    reply = read(dst / "response.json")
    reply["native"][p.name] = sha(p)
    write(dst / "response.json", reply)
    with pytest.raises(ValueError):
        d.accept(q, dst, digest(reply))
    assert leases.status(q, True)["received"] == 0


def test_expiry_between_inspect_and_publish(task, result, monkeypatch):
    q, src, pin = task
    dst, key = result
    real = d.prepare

    def transfer(*args):
        pixel = real(*args)
        d.manage(q, src, pin)
        leases.claim(q, "two", 360)
        return pixel

    monkeypatch.setattr(d, "prepare", transfer)
    with pytest.raises(ValueError, match="Expired"):
        d.accept(q, dst, key)
    assert not list(q.glob("frame-*"))
    assert leases.status(q, True)["active"] == 1


def test_wrong_pin_and_redirect(task, result):
    q, _, _ = task
    dst, key = result
    with pytest.raises(ValueError):
        d.accept(q, dst, "0" * 64)
    path = dst / "native/0240.exr"
    moved = path.rename(dst / "moved.exr")
    path.symlink_to(moved)
    with pytest.raises(ValueError):
        d.accept(q, dst, key)
    assert not leases.status(q, True)["received"]
