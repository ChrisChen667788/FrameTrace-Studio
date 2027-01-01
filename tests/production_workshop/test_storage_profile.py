import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest

from frametrace import storage_profile as storage
from frametrace.continuity import selected_root
from frametrace.store import Store


@pytest.fixture()
def profile(tmp_path, monkeypatch):
    mount = tmp_path / "sample volume"
    root = mount / "work"
    for name in ("projects", "render", "tmp", "tests", "workspace"):
        (root / name).mkdir(parents=True)
    (root / "workspace/workspace.sqlite").touch()
    cfg = {"root": str(root), "mount": str(mount), "uuid": str(uuid4())}
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setattr(storage, "PROFILE", path)
    monkeypatch.setattr(Path, "is_mount", lambda path: path == mount and path.is_dir())
    info = {
        "VolumeUUID": cfg["uuid"],
        "MountPoint": str(mount),
        "Internal": False,
        "Writable": True,
    }
    monkeypatch.setattr(storage, "_mounted_info", lambda _: info)
    monkeypatch.delenv("FT_POINTER", raising=False)
    for name in ("TMPDIR", "TMP", "TEMP"):
        monkeypatch.setenv(name, "")
    monkeypatch.setattr(storage.tempfile, "tempdir", None)
    return root, info


def test_no_profile_leaves_defaults_and_explicit_destination(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "PROFILE", tmp_path / "absent")
    monkeypatch.delenv("FT_POINTER", raising=False)
    assert selected_root(storage.BASE / "workspace") == storage.BASE / "workspace"
    assert storage.output_path(None, tmp_path, "render", "wet") == tmp_path
    with pytest.raises(SystemExit):
        storage.output_path(argparse.ArgumentParser(), None, "render", "wet")
    assert not list(tmp_path.iterdir())


def test_profile_routes_service_and_auto_exports(profile, tmp_path):
    root, _ = profile
    assert selected_root(storage.BASE / "workspace") == root / "workspace"
    assert selected_root(tmp_path / "isolated") == tmp_path / "isolated"
    assert Path(storage.tempfile.gettempdir()) == root / "tmp"
    assert Path(os.environ["TEMP"]) == root / "tmp"
    files = [
        storage.output_path(None, None, "projects", "mill", ".json") for _ in range(2)
    ]
    assert files[0] != files[1]
    assert all(f.parent == root / "projects" and not f.exists() for f in files)
    assert storage.output_path(None, None, "render", "wet").parent == root / "render"


@pytest.mark.parametrize(
    "fault",
    [
        "wrong_uuid",
        "unmounted",
        "internal",
        "readonly",
        "bad_root",
        "redirected",
        "no_database",
        "malformed",
    ],
)
def test_storage_faults_never_fall_back_to_local(profile, tmp_path, fault):
    root, info = profile
    if fault == "unmounted":
        root.parent.rename(tmp_path / "detached")
    elif fault == "wrong_uuid":
        info["VolumeUUID"] = str(uuid4())
    elif fault == "readonly":
        info["Writable"] = False
    elif fault == "internal":
        info["Internal"] = True
    elif fault == "bad_root":
        cfg = json.loads(storage.PROFILE.read_text())
        cfg["root"] = str(tmp_path)
        storage.PROFILE.write_text(json.dumps(cfg))
    elif fault == "redirected":
        (root / "render").rmdir()
        (root / "render").symlink_to(tmp_path)
    elif fault == "no_database":
        (root / "workspace/workspace.sqlite").unlink()
    else:
        storage.PROFILE.write_text("{")
    with pytest.raises((ValueError, OSError)):
        selected_root(storage.BASE / "workspace")
    with pytest.raises(SystemExit):
        storage.output_path(argparse.ArgumentParser(), None, "render", "wet")
    if fault == "unmounted":
        assert not root.parent.exists()


def test_replaced_workspace_cannot_recreate_database(tmp_path):
    home = tmp_path / "unit"
    app = Store(home, seed_samples=False)
    try:
        home.rename(tmp_path / "previous")
        home.mkdir()
        with pytest.raises(OSError, match="目录已替换"), app.tx():
            pytest.fail("Unexpected connection")
        assert not (home / "workspace.sqlite").exists()
    finally:
        app.close()


def test_cinema_implicit_output_reports_new_external_path(profile, monkeypatch, capsys):
    from tools import cinema_pass

    root, _ = profile
    destinations = []

    def dry_run(path, task, **kwargs):
        destinations.append(path)
        return {"shot": task["shot"]}

    monkeypatch.setattr(cinema_pass, "produce", dry_run)
    cinema_pass.main(["--shot", "wet"])
    report = json.loads(capsys.readouterr().out)
    assert Path(report["output"]) == destinations[0]
    assert destinations[0].parent == root / "render"
    assert not destinations[0].exists()


def test_detach_between_app_import_and_store_open(profile, tmp_path):
    root, _ = profile
    selected = selected_root(storage.BASE / "workspace")
    root.parent.rename(tmp_path / "unmounted")
    with pytest.raises(ValueError, match="未挂载"):
        Store(selected, seed_samples=False)
    assert not root.parent.exists()
