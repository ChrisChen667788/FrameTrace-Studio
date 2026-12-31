import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

from frametrace.decision_local.__main__ import main
from frametrace.decision_local.files import digest
from frametrace.decision_local.migration import export, install
from frametrace.projects import sample


def source(root, version):
    for name in ("images", "plugins", "projects"):
        (root / name).mkdir(parents=True)
    config = {
        "locale": "zh",
        "schema": version,
        "theme": "dark" if version == 1 else "light",
        "extra": "local-only",
    }
    (root / "config.json").write_text(json.dumps(config))
    projects = []
    for i in range(30):
        key = f"case-{i:02}"
        p = sample(["heat", "flange", "panel"][i % 3]).model_copy(update={"title": key})
        (root / "projects" / f"{key}.json").write_text(p.model_dump_json())
        projects.append(key)
    plugin = root / "plugins/test.zip"
    with zipfile.ZipFile(plugin, "w") as archive:
        archive.writestr(
            "descriptor.json", json.dumps({"name": "offline", "version": version})
        )
    image = root / "images/base.tar"
    with tarfile.open(image, "w") as archive:
        for name, obj in (
            ("oci-layout", {"imageLayoutVersion": "1.0.0"}),
            ("index.json", {"schemaVersion": 2, "manifests": []}),
        ):
            payload = json.dumps(obj).encode()
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return {
        "projects": projects,
        "dependencies": [
            {
                "kind": "plugins",
                "id": "test",
                "requires": ["base"],
                "sha256": digest(plugin),
            },
            {"kind": "images", "id": "base", "requires": [], "sha256": digest(image)},
        ],
    }


def bundle(root, v):
    src = root / f"source{v}"
    out = root / f"release{v}"
    spec = source(src, v)
    report = export(src, out, spec)
    return out, report["manifest"]


def test_30_projects_blank_install_and_in_place_rollback(tmp_path):
    a, ha = bundle(tmp_path, 1)
    b, hb = bundle(tmp_path, 2)
    target = tmp_path / "site"
    preview = install(a, target, 1)
    assert preview["order"] == ["base", "test"] and not target.exists()
    assert "local-only" not in (a / "config.json").read_text()
    install(a, target, 1, apply=True, expected=ha)
    assert install(b, target, 1)["issues"] == ["目标版本过高"]
    with pytest.raises(ValueError):
        install(b, target, 2, apply=True, previous="stale", expected=hb)
    report = install(b, target, 2, apply=True, previous=ha, expected=hb)
    assert report["projects"] == 30 and digest(target / "manifest.json") == hb
    assert report["changed"] == ["config.json", "plugins/test.zip"]
    for file in (tmp_path / "source2/projects").glob("*.json"):
        assert digest(file) == digest(target / "projects" / file.name)
    result = install(
        report["backup"], target, 1, apply=True, expected=ha, previous=hb, rollback=True
    )
    assert result["operation"] == "rollback"
    for file in a.rglob("*"):
        if file.is_file():
            assert digest(file) == digest(target / file.relative_to(a))


def test_missing_pins_missing_files_and_unsafe_paths(tmp_path):
    src = tmp_path / "input"
    spec = source(src, 1)
    dest = tmp_path / "release"
    spec["dependencies"][0]["sha256"] = "a" * 64
    with pytest.raises(ValueError, match="摘要"):
        export(src, dest, spec)
    spec["projects"][0] = "../secret"
    with pytest.raises(ValueError, match="代号"):
        export(src, dest, spec)
    assert not dest.exists()
    b, hb = bundle(tmp_path, 2)
    (b / "plugins/test.zip").unlink()
    (b / "images/base.tar").unlink()
    target = tmp_path / "site"
    preview = install(b, target, 2)
    assert {"缺少 plugins/test.zip", "缺少 images/base.tar"} <= set(preview["issues"])
    with pytest.raises(ValueError):
        install(b, target, 2, apply=True, expected=hb)
    assert not target.exists()
    (b / "plugins/test.zip").symlink_to(src / "plugins/test.zip")
    with pytest.raises(ValueError, match="链接"):
        install(b, target, 2)


def test_interrupted_rename_restores_original_and_preserves_unlisted_files(
    tmp_path, monkeypatch
):
    a, ha = bundle(tmp_path, 1)
    b, hb = bundle(tmp_path, 2)
    target = tmp_path / "site"
    install(a, target, 1, apply=True, expected=ha)
    original = Path.rename

    def fail(self, other):
        if self.name == "staged":
            raise OSError("interrupted")
        return original(self, other)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError):
        install(b, target, 2, apply=True, previous=ha, expected=hb)
    assert digest(target / "manifest.json") == ha
    (target / "user.txt").write_text("keep")
    with pytest.raises(ValueError, match="清单外"):
        install(b, target, 2, apply=True, previous=ha, expected=hb)
    assert (target / "user.txt").read_text() == "keep"


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): digest(path)
        for path in root.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize("as_target", [True, False])
def test_all_faults_listed_without_leaking_project_or_partial_install(
    tmp_path, as_target
):
    a, ha = bundle(tmp_path, 1)
    b, hb = bundle(tmp_path, 2)
    broken = a if as_target else b
    missing = [
        "config.json",
        "projects/case-29.json",
        "plugins/test.zip",
        "images/base.tar",
    ]
    for name in missing:
        (broken / name).unlink()
    (broken / "projects/case-01.json").write_text('{"secret":"private-raw-value"}')
    (broken / "projects/case-02.json").write_text("{")
    initial = snapshot(tmp_path)
    preview = install(b, a, 2)
    details = " ".join(preview["issues"])
    for name in [*missing, "projects/case-01.json", "projects/case-02.json"]:
        assert name in details
    assert "private-raw-value" not in json.dumps(preview)
    assert ("当前目录" in details) is as_target
    assert not preview["applied"]
    with pytest.raises(ValueError, match="case-29"):
        install(b, a, 2, apply=True, expected=hb, previous=ha)
    assert snapshot(tmp_path) == initial


def test_cli_bound_rollback_preview_and_original_diff(tmp_path, capsys):
    a, ha = bundle(tmp_path, 1)
    src = tmp_path / "modified"
    spec = source(src, 2)
    file = "projects/case-08.json"
    amended = json.loads((src / file).read_bytes())
    amended["title"] = "new"
    (src / file).write_text(json.dumps(amended, ensure_ascii=False))
    b = tmp_path / "new"
    hb = export(src, b, spec)["manifest"]
    target = tmp_path / "site"
    install(a, target, 1, apply=True, expected=ha)
    go = install(b, target, 2, apply=True, previous=ha, expected=hb)
    backup = Path(go["backup"])
    initial = snapshot(tmp_path)
    args = [
        "--source",
        str(backup),
        "--output",
        str(target),
        "--host",
        "1",
        "--expected",
        ha,
        "--previous",
        hb,
    ]
    assert main(["preview", "--rollback", *args]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert not plan["applied"] and plan["operation"] == "rollback"
    assert plan["changes"]["modified"] == ["config.json", "plugins/test.zip", file]
    assert plan["changes"]["added"] == plan["changes"]["removed"] == []
    assert plan["projects_unchanged"] == 29
    assert plan["config_changes"] == {
        "schema": {"before": 2, "after": 1},
        "theme": {"before": "light", "after": "dark"},
    }
    assert main(["preview", "--rollback", *args[:-1], ha]) == 3
    assert json.loads(capsys.readouterr().out)["issues"]
    assert snapshot(tmp_path) == initial
    assert main(["rollback", *args]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["applied"] and receipt["changes"] == plan["changes"]
    assert receipt["verified_projects"] == 30
    assert not receipt["independent_acceptance"]
    assert snapshot(target) == snapshot(a)
    assert snapshot(Path(receipt["backup"])) == snapshot(b)


def test_bad_rollback_location_never_reports_ready(tmp_path):
    a, ha = bundle(tmp_path, 1)
    target = tmp_path / "site"
    fake = tmp_path / ".site.backup-typo"
    a.rename(fake)
    assert install(fake, target, 1, rollback=True)["issues"]
    install(fake, target, 1, apply=True, expected=ha)
    initial = snapshot(tmp_path)
    assert install(fake, target, 1, rollback=True)["issues"]
    with pytest.raises(ValueError, match="备份"):
        install(fake, target, 1, apply=True, expected=ha, previous=ha, rollback=True)
    assert snapshot(tmp_path) == initial


@pytest.mark.parametrize("existing", [True, False])
def test_default_install_rechecks_each_file_after_switch(
    tmp_path, monkeypatch, existing
):
    a, ha = bundle(tmp_path, 1)
    b, hb = bundle(tmp_path, 2)
    target = tmp_path / "site"
    if existing:
        install(a, target, 1, apply=True, expected=ha)
    original = Path.rename

    def change_at_switch(path, destination):
        result = original(path, destination)
        if path.name == "staged":
            (result / "projects/case-17.json").write_text("{}")
        return result

    monkeypatch.setattr(Path, "rename", change_at_switch)
    with pytest.raises(ValueError, match="interrupted"):
        install(
            b, target, 2, apply=True, expected=hb, previous=ha if existing else None
        )
    assert target.exists() is existing
    if existing:
        assert snapshot(a) == snapshot(target)
    (recovered,) = tmp_path.glob(".site.interrupted-*")
    assert (recovered / "projects/case-17.json").read_text() == "{}"
    assert not list(tmp_path.glob(".site.backup-*"))


def test_changed_backup_blocks_success_and_preserves_edit(tmp_path, monkeypatch):
    a, ha = bundle(tmp_path, 1)
    b, hb = bundle(tmp_path, 2)
    target = tmp_path / "site"
    install(a, target, 1, apply=True, expected=ha)
    original = Path.rename

    def change_backup(path, destination):
        result = original(path, destination)
        if path.name == "staged":
            (backup,) = tmp_path.glob(".site.backup-*")
            (backup / "projects/case-21.json").write_text("changed")
        return result

    monkeypatch.setattr(Path, "rename", change_backup)
    with pytest.raises(ValueError, match="备份目录.*case-21.*复核失败"):
        install(b, target, 2, apply=True, expected=hb, previous=ha)
    assert digest(target / "manifest.json") == ha
    assert (target / "projects/case-21.json").read_text() == "changed"
    assert not list(tmp_path.glob(".site.backup-*"))
