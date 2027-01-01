"""Synthetic EXR and volume tests using temporary folders only. No Blender or GPU."""

import errno
from types import SimpleNamespace

import pytest

from frametrace import cg_negative as neg
from frametrace import cg_reel as reel
from frametrace.cg_render import RESERVE, read, write
from tools import cg_transport as transport


@pytest.fixture
def image():
    np = pytest.importorskip("numpy")
    exr = pytest.importorskip("OpenEXR", minversion="3.5")
    return np, exr


def no_links(*args):
    raise OSError(errno.ENOTSUP, "test volume has no hard links")


def test_exclusive_fallback_does_not_clobber(tmp_path, monkeypatch):
    src = tmp_path / "source"
    out = tmp_path / "out"
    src.write_bytes(b"source")
    monkeypatch.setattr(neg.os, "link", no_links)
    assert neg.publish_verified(src, out) == "exclusive_copy"
    assert out.read_bytes() == src.read_bytes()
    src.write_bytes(b"different")
    with pytest.raises(FileExistsError):
        neg.publish_verified(src, out)
    assert out.read_bytes() == b"source"
    with pytest.raises(FileExistsError):
        reel.exclusive_file(out, b"bad")
    assert out.read_bytes() == b"source"


def test_copy_corruption_does_not_create_receipt(tmp_path, monkeypatch, image):
    np, _ = image
    dest = tmp_path / "test.exr"
    monkeypatch.setattr(neg.os, "link", no_links)
    monkeypatch.setattr(
        neg.shutil, "copyfileobj", lambda _src, out, _length: out.write(b"bad")
    )
    with pytest.raises(ValueError, match="独占写入"):
        neg.store_linear(dest, np.ones((2, 2, 4), np.float32), 1, "0" * 64)
    assert dest.read_bytes() == b"bad"
    with pytest.raises(ValueError):
        neg.store_linear(dest, np.ones((2, 2, 4), np.float32), 1, "0" * 64)
    assert list(tmp_path.iterdir()) == [dest]


def test_permissions_are_not_missing_feature(tmp_path, monkeypatch):
    def denied(*args):
        raise PermissionError(errno.EACCES, "not writable")

    monkeypatch.setattr(neg.os, "link", denied)
    with pytest.raises(PermissionError):
        neg.publish_verified(tmp_path / "src", tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_exr_fallback_end_to_end(tmp_path, monkeypatch, image):
    np, _ = image
    monkeypatch.setattr(neg.os, "link", no_links)
    dest = tmp_path / "0051.exr"
    values = np.full((32, 64, 4), 0.12345678, dtype=np.float32)
    values[0, 0] = (-0.125, 8.0, 1.0, 0.5)
    result = neg.store_linear(dest, values, 51, "1" * 64)
    assert result["publication"] == "exclusive_copy"
    pixels, header = neg.open_linear(dest)
    assert np.array_equal(values, pixels) and header["ftFrame"] == 51


@pytest.mark.parametrize(
    "change", [{"key": "other"}, {"path": "other"}, {"format": "apfs"}, {"block": 4096}]
)
def test_profile_revalidates_persistent_identity(tmp_path, monkeypatch, change):
    original = {
        "path": str(tmp_path),
        "key": "demo",
        "format": "exfat",
        "block": 131072,
        "device": 50,
    }
    profile = tmp_path / "volume.json"
    write(profile, original)
    live = dict(original, device=51)
    monkeypatch.setattr(reel, "bind", lambda folder: live)
    assert reel.bound(profile) == (tmp_path, 51)
    live.update(change)
    with pytest.raises(ValueError, match="核对"):
        reel.bound(profile)


def test_same_device_or_indirect_path(tmp_path, monkeypatch):
    workspace = tmp_path / "FrameTrace-EXR" / "sample"
    workspace.mkdir(parents=True)
    monkeypatch.setattr(reel, "checked_volume", lambda: tmp_path)
    monkeypatch.setattr(reel, "volume", lambda folder: {})
    with pytest.raises(ValueError, match="混用"):
        reel.bind(workspace)
    ptr = workspace.parent / "alias"
    ptr.symlink_to(workspace, target_is_directory=True)
    with pytest.raises(ValueError, match="独立盘"):
        reel.bind(ptr)


def test_space_and_reserve(tmp_path, monkeypatch):
    dev = tmp_path.stat().st_dev
    need = 2 * neg.budget(3840, 2160, 1440, 0)["required_free_bytes"] - RESERVE
    free = SimpleNamespace(free=need)
    monkeypatch.setattr(reel.shutil, "disk_usage", lambda folder: free)
    assert reel.capacity(tmp_path)["two_copies_fit"]
    reel.space(tmp_path, dev, need)
    with pytest.raises(OSError):
        reel.space(tmp_path, dev + 1, need)
    free.free -= 1
    assert not reel.capacity(tmp_path)["two_copies_fit"]
    with pytest.raises(OSError):
        reel.space(tmp_path, dev, need)


def test_distinct_frames_and_bounds(tmp_path, image):
    chart = transport.Chart(64, 32)
    p = tmp_path / "chart.exr"
    first, expected = chart.frame(1)
    last, other = chart.frame(1440)
    assert first != last and expected != other
    assert (first, expected) == chart.frame(1)
    p.write_bytes(last)
    transport.verify_one(p, 1440, other, 64, 32)
    with pytest.raises(ValueError, match="错序"):
        transport.verify_one(p, 1, other, 64, 32)
    with pytest.raises(ValueError, match="画幅"):
        transport.verify_one(p, 1440, other, 65, 32)
    with pytest.raises(ValueError, match="浮点值"):
        transport.verify_one(p, 1440, expected, 64, 32)
    with pytest.raises(ValueError):
        neg.open_linear(p)
    for bad in [0, 1441, True, 1.0]:
        with pytest.raises(ValueError):
            chart.frame(bad)
    for bad in [(31, 32), (64, 16), (64, 33)]:
        with pytest.raises(ValueError):
            transport.Chart(*bad)


@pytest.mark.parametrize(
    "corrupt", ["tag", "window", "compression", "pixels", "half", "frame"]
)
def test_decode_checks_header_and_float_bytes(tmp_path, image, corrupt):
    np, exr = image
    rgba = np.ones((32, 64, 4), np.float32)
    expected = neg.hash_pixels(rgba)
    hdr = {
        "ftTestOnly": transport.TAG,
        "ftTestFrame": 21,
        "compression": exr.ZIP_COMPRESSION,
    }
    if corrupt == "tag":
        hdr["ftTestOnly"] = "not-a-target"
    elif corrupt == "window":
        hdr["displayWindow"] = (
            np.array([0, 0], dtype=np.int32),
            np.array([64, 31], dtype=np.int32),
        )
    elif corrupt == "compression":
        hdr["compression"] = exr.PIZ_COMPRESSION
    elif corrupt == "pixels":
        rgba[12, 13, 0] = np.nextafter(np.float32(1), np.float32(2))
    elif corrupt == "half":
        rgba = rgba.astype(np.float16)
    else:
        hdr["ftTestFrame"] = 22
    path = tmp_path / "sample.exr"
    with exr.File(hdr, {"RGBA": rgba}, num_threads=1) as obj:
        obj.write(str(path))
    error = "浮点值" if corrupt in {"pixels", "half"} else "错序"
    with pytest.raises(ValueError, match=error):
        transport.verify_one(path, 21, expected, 64, 32)


@pytest.fixture
def trial(tmp_path, image, monkeypatch):
    # Exercise the actual two-pass writer with small charts; no claim about UHD.
    root = tmp_path.resolve()
    target = root / "temp"
    target.mkdir()
    profile = root / "volume.json"
    report = root / "decoded.json"
    dev = root.stat().st_dev
    chart = transport.Chart(64, 32)
    verify = transport.verify_one
    monkeypatch.setattr(transport, "bound", lambda path: (root, dev))
    monkeypatch.setattr(transport, "Chart", lambda: chart)
    monkeypatch.setattr(
        transport, "verify_one", lambda p, n, pixel: verify(p, n, pixel, 64, 32)
    )
    monkeypatch.setattr(
        reel.shutil, "disk_usage", lambda folder: SimpleNamespace(free=20 * 2**30)
    )
    return profile, target, report


def test_resume_never_replaces_another_writer(trial):
    _profile, target, report = trial
    transport.exercise(*trial, 2)
    f = target / "0001.exr"
    inode = f.stat().st_ino
    transport.exercise(*trial, 2)
    state = read(report)
    assert f.stat().st_ino == inode and state["read"] == 2 and state["complete"]
    assert not state["signed_off"] and not state["rendered_master"]
    f.write_bytes(b"other writer")
    with pytest.raises(ValueError, match="不匹配"):
        transport.exercise(*trial, 2)
    assert f.read_bytes() == b"other writer"
    assert read(report)["complete"] is False and read(report)["read"] == 0


def test_final_device_swap_cannot_issue_complete(trial, monkeypatch):
    profile, target, report = trial
    dev = target.stat().st_dev
    identities = iter([(target.parent, dev), (target.parent, dev + 1)])
    monkeypatch.setattr(transport, "bound", lambda path: next(identities))
    with pytest.raises(ValueError, match="介质变化"):
        transport.exercise(*trial, 1)
    assert (profile.parent / "written.json").exists()
    assert read(report)["complete"] is False


def test_external_link_after_writing_not_read(trial, monkeypatch):
    _profile, target, report = trial
    marker = target / "0001.exr"
    original = transport.write
    real_sha = transport.sha

    def swap(p, data):
        original(p, data)
        if p.name == "written.json":
            renamed = marker.with_name("other")
            marker.rename(renamed)
            marker.symlink_to(renamed)

    def checked(p):
        assert not p.is_symlink()
        return real_sha(p)

    monkeypatch.setattr(transport, "write", swap)
    monkeypatch.setattr(transport, "sha", checked)
    with pytest.raises(ValueError, match="读取前"):
        transport.exercise(*trial, 1)
    assert read(report)["complete"] is False


def test_pause_and_resume(trial):
    profile, target, report = trial
    pause = profile.parent / "PAUSE"
    pause.touch()
    with pytest.raises(ValueError, match="暂停"):
        transport.exercise(*trial, 2)
    assert not list(target.iterdir()) and not read(report)["complete"]
    pause.unlink()
    transport.exercise(*trial, 2)
    assert read(report)["complete"]


@pytest.mark.parametrize("bad", ["DECODED.json", "written.json", "pause"])
def test_profile_must_not_replace_receipts(tmp_path, monkeypatch, bad):
    import sys

    root = tmp_path.resolve()
    p = root / "projects" / bad
    p.parent.mkdir()
    monkeypatch.setattr(transport, "checked_volume", lambda: root)
    monkeypatch.setattr(sys, "argv", ["cg_transport", "bind", str(p), str(root)])
    with pytest.raises(ValueError, match="同名"):
        transport.main()
    assert not p.exists()
