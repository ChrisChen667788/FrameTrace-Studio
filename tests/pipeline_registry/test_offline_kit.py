"""Small isolated fake wheel. The large native wheel validation runs separately."""

import base64
import hashlib
import os
import subprocess

import pytest

from tools import offline_kit as kit


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    project = tmp_path / "source"
    project.mkdir()
    folder = tmp_path / "cache"
    records = folder / "sample-1.dist-info"
    records.mkdir(parents=True)
    for name in (
        "client/release/index.html",
        "frametrace/__init__.py",
        "frametrace/advisor/roadmap.json",
        "docs/paired86.json",
        "THIRD_PARTY.txt",
    ):
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("", encoding="utf-8")
    package = "sha256:" + hashlib.sha256(b"mock archive").hexdigest()
    (project / "uv.lock").write_text(
        '[[package]]\nname="frametrace"\ndependencies=[{name="sample"}]\n[[package]]\nname="sample"\nwheels=[{hash="'
        + package
        + '"}]\n'
    )
    sample = b"code = 42\n"
    check = (
        base64.urlsafe_b64encode(hashlib.sha256(sample).digest()).decode().rstrip("=")
    )
    (folder / "sample.py").write_bytes(sample)
    (records / "RECORD").write_text(
        f"sample.py,sha256={check},{len(sample)}\nsample-1.dist-info/RECORD,,\n"
    )
    monkeypatch.setattr(kit, "cached", lambda pkg, cache: (cache, package))
    return project, folder, tmp_path / "bundle"


def test_restore(fixture):
    project, cache, location = fixture
    summary = kit.prepare(project, cache, location)
    checksum = summary["manifest_sha256"]
    sidecar = location / "._web"
    sidecar.write_bytes(bytes.fromhex("00051607"))
    target = project.parent / "clean"
    assert kit.install(project, location, checksum, target) == summary
    assert not (target / "._web").exists()
    python = target / (
        ".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python"
    )
    subprocess.run(
        [str(python), "-B", "-I", "-c", "import sample; assert sample.code == 42"],
        check=True,
    )
    with pytest.raises(FileExistsError):
        kit.install(project, location, checksum, target)
    assert python.exists()


def test_reject_untrusted(fixture):
    project, cache, location = fixture
    checksum = kit.prepare(project, cache, location)["manifest_sha256"]
    with pytest.raises(ValueError):
        kit.verify(project, location, "0" * 64)
    extra = location / "._web"
    extra.write_bytes(b"not a sidecar")
    with pytest.raises(ValueError):
        kit.verify(project, location, checksum)
    extra.unlink()
    (location / "python/sample.py").write_text("changed")
    with pytest.raises(ValueError):
        kit.install(project, location, checksum, project.parent / "tampered")
    assert not (project.parent / "tampered").exists()


def test_all_member_problems_before_install(fixture):
    project, cache, kit_dir = fixture
    checksum = kit.prepare(project, cache, kit_dir)["manifest_sha256"]
    (kit_dir / "web/index.html").unlink()
    (kit_dir / "app/docs/paired86.json").unlink()
    (kit_dir / "python/sample.py").write_bytes(b"changed")
    (kit_dir / "unplanned.bin").write_bytes(b"x")
    target = project.parent / "never-installed"
    with pytest.raises(ValueError) as caught:
        kit.install(project, kit_dir, checksum, target)
    for issue in (
        "missing web/index.html",
        "missing app/docs/paired86.json",
        "changed python/sample.py",
        "extra unplanned.bin",
    ):
        assert issue in str(caught.value)
    assert not target.exists()


def test_reject_bad_cache(fixture):
    project, cache, location = fixture
    (cache / "sample.py").write_text("corrupt")
    with pytest.raises(ValueError):
        kit.prepare(project, cache, location)
    assert not location.exists()


@pytest.mark.parametrize("name", ["../unsafe", "/other", "a/../b", "a\\b", "C:/path"])
def test_paths(name):
    with pytest.raises(ValueError):
        kit.safe(name)


def test_exfat_sidecars_are_not_render_artifacts(tmp_path, monkeypatch):
    import json
    import zipfile

    from frametrace import media
    from frametrace.package import compile_project
    from frametrace.projects import extract

    def render(project, shots, tmp, cache, voice, audio_hits):
        clips = tmp / "shots"
        clips.mkdir()
        (clips / "S01.mp4").write_bytes(b"clip")
        (clips / "._S01.mp4").write_bytes(b"finder metadata")
        for file in ("movie.mp4", "poster.jpg", "captions.srt"):
            (tmp / file).write_bytes(b"mock")
        (tmp.parent / ".DS_Store").write_bytes(b"metadata")
        (tmp.parent / "._movie.mp4").write_bytes(b"finder")
        return {"deliverables": [], "warnings": []}

    monkeypatch.setattr(media, "_render", render)
    project = extract("复验", ["原稿。"])
    project.voice = False
    out = tmp_path / "edited"
    compile_project(project, out, tmp_path / "cache", tmp_path / "assets")
    assert (out / "shots/S01.mp4").read_bytes() == b"clip"
    assert (
        not (out / "shots/._S01.mp4").exists()
        or (out / "shots/._S01.mp4").read_bytes() != b"finder metadata"
    )
    with zipfile.ZipFile(out / "bundle.zip") as archive:
        for names in (archive.namelist(), json.loads(archive.read("sha256.json"))):
            assert "shots/S01.mp4" in names
            assert not any(
                "/._" in x or x.startswith(("._", ".DS_Store")) for x in names
            )
