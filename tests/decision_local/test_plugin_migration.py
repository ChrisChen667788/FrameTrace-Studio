"""No Blender or provider required. Real host exercise lives in blender_migration.py."""

import json
import stat
import subprocess
import zipfile
from pathlib import Path

import pytest

from frametrace.decision_local import plugin_package as pkg
from frametrace.decision_local import plugin_runtime as runtime
from frametrace.decision_local.__main__ import main
from frametrace.decision_local.files import digest, emit
from frametrace.decision_local.migration import _lock, export, install, run_plugin
from frametrace.projects import sample


def source(root, version=1, kind="heat"):
    (root / "projects").mkdir(parents=True)
    (root / "projects/example.json").write_text(sample(kind).model_dump_json(), "utf-8")
    emit(root / "config.json", {"theme": "dark", "locale": "zh", "schema": version})
    dep = pkg.pack(version, root / "plugins")["dependency"]
    return {"projects": ["example"], "dependencies": [dep]}


def release(root, version):
    src = root / f"src-{version}"
    dest = root / f"bundle-{version}"
    return dest, export(src, dest, source(src, version))["manifest"]


@pytest.fixture(autouse=True)
def forbid_host(monkeypatch):
    def reject(*args, **kwargs):
        pytest.fail("unexpected process")

    monkeypatch.setattr(subprocess, "run", reject)


@pytest.mark.parametrize("version", [1, 2])
def test_activation_is_explicit_and_bound_to_both_release_and_manifest(
    tmp_path, version
):
    bundle, expected = release(tmp_path, version)
    target = tmp_path / "site"
    good = install(bundle, target, 2, plugin_pin=pkg.PINS[version])
    assert good["plugin"]["contract"]["version"] == version
    assert not good["issues"] and not good["executed_plugins"]
    for pin in ("", "bad", pkg.PINS[3 - version]):
        with pytest.raises(ValueError, match="摘要"):
            install(bundle, target, 2, apply=True, expected=expected, plugin_pin=pin)
    assert not target.exists()
    default = install(bundle, target, 2, apply=True, expected=expected)
    assert default["applied"] and not default["executed_plugins"]
    out = tmp_path / "output"
    with pytest.raises(ValueError, match="清单"):
        run_plugin(target, out, 2, expected="stale", plugin_pin=pkg.PINS[version])
    with pytest.raises(ValueError, match="摘要"):
        run_plugin(target, out, 2, expected=expected, plugin_pin=pkg.PINS[3 - version])
    with pytest.raises(ValueError, match="单独"):
        run_plugin(
            target,
            target / "output",
            2,
            expected=expected,
            plugin_pin=pkg.PINS[version],
        )
    assert not out.exists() and not (target / "output").exists()


@pytest.mark.parametrize(
    ("fault", "why"),
    [
        ("tamper", "摘要"),
        ("epoch", "版本"),
        ("range", "版本"),
        ("permission", "越权"),
        ("conflict", "别名冲突"),
        ("alias", "别名"),
        ("loop", "循环依赖"),
        ("dependency", "缺依赖"),
        ("entry", "入口"),
        ("symlink", "普通文件"),
        ("traversal", "普通文件"),
        ("missing", "普通文件"),
        ("extra", "普通文件"),
        ("duplicate_json", "清单"),
        ("oversize", "64 KiB"),
        ("corrupt", "ZIP"),
        ("compression", "普通文件"),
    ],
)
def test_self_pinned_faulty_packages_are_never_run(tmp_path, fault, why):
    # Even if the sender and operator pin the same modified ZIP, it must be
    # recognized by the built-in contract and release digest before activation.
    a, ha = release(tmp_path, 1)
    target = tmp_path / "site"
    install(a, target, 1, apply=True, expected=ha)
    src = tmp_path / "malformed"
    spec = source(src, 2)
    archive = src / "plugins" / pkg.ARCHIVE
    with zipfile.ZipFile(archive) as z:
        info, entry = z.infolist()
        metadata = json.loads(z.read(info))
        code = z.read(entry)
    metadata.update(
        {
            "epoch": {"epoch": 0},
            "range": {"min": 600},
            "permission": {"permissions": ["scene.markers", "network"]},
            "conflict": {"aliases": ["name", "ＮＡＭＥ"]},
            "alias": {"aliases": ["other"]},
            "loop": {"requires": [pkg.MODULE]},
            "dependency": {"requires": ["absent"]},
            "entry": {"entry": "other.py"},
        }.get(fault, {})
    )
    if fault == "tamper":
        code += b"\nraise RuntimeError('must not run')\n"
    if fault == "traversal":
        entry.filename = "../outside.py"
    if fault == "symlink":
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
    if fault == "compression":
        entry.compress_type = zipfile.ZIP_DEFLATED
    body = json.dumps(metadata, sort_keys=True)
    if fault == "duplicate_json":
        body = '{"id":"forged",' + body[1:]
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr(info, body)
        if fault != "missing":
            z.writestr(entry, code)
        if fault == "extra":
            z.writestr("unexpected.py", "")
    if fault == "oversize":
        archive.write_bytes(b"x" * (pkg.LIMIT + 1))
    if fault == "corrupt":
        archive.write_bytes(b"not an archive")
    pin = spec["dependencies"][0]["sha256"] = digest(archive)
    candidate = tmp_path / "bundle"
    expected = export(src, candidate, spec)["manifest"]
    preview = install(candidate, target, 2, plugin_pin=pin)
    assert any(why in item for item in preview["issues"])
    with pytest.raises(ValueError, match=why):
        install(
            candidate,
            target,
            2,
            apply=True,
            expected=expected,
            previous=ha,
            plugin_pin=pin,
        )
    assert digest(target / "manifest.json") == ha
    assert not list(tmp_path.rglob("outside.py"))
    assert not list(tmp_path.glob(".site.backup-*"))


@pytest.mark.parametrize("previous", [False, True])
@pytest.mark.parametrize("fault", ["timeout", "frames", "reopen"])
def test_post_switch_failure_restores_entire_directory(
    tmp_path, monkeypatch, previous, fault
):
    a, ha = release(tmp_path, 1)
    b, hb = release(tmp_path, 2)
    target = tmp_path / "site"
    if previous:
        install(a, target, 1, apply=True, expected=ha)
    calls = []

    def fail(path, mode):
        assert digest(target / "manifest.json") == hb
        calls.append(path)
        data = json.loads((path / "plan.json").read_bytes())
        assert data["version"] == 2
        if fault == "timeout":
            raise subprocess.TimeoutExpired("blender", 75)
        if fault == "frames" or mode == "reopen":
            return {"scenes": {}}
        return {"scenes": runtime._expected(data["plans"], 2)}

    monkeypatch.setattr(runtime, "_launch", fail)
    with pytest.raises((ValueError, subprocess.TimeoutExpired)):
        install(
            b,
            target,
            2,
            apply=True,
            expected=hb,
            previous=ha if previous else None,
            plugin_pin=pkg.PINS[2],
        )
    assert calls and all(not path.exists() for path in calls)
    assert target.exists() == previous
    if previous:
        for path in a.rglob("*"):
            if path.is_file():
                assert digest(target / path.relative_to(a)) == digest(path)
    assert not list(tmp_path.glob(".site.backup-*"))
    assert not list(tmp_path.glob(".site.interrupted-*"))


def test_dependency_conflict_missing_files_and_cad_only(tmp_path):
    src = tmp_path / "src"
    spec = source(src, kind="flange")
    dest = tmp_path / "release"
    target = tmp_path / "site"
    spec["dependencies"][0]["requires"] = [pkg.MODULE]
    with pytest.raises(ValueError, match="循环依赖"):
        export(src, dest, spec)
    spec["dependencies"][0]["requires"] = []
    export(src, dest, spec)
    assert "影片" in install(dest, target, 1, plugin_pin=pkg.PINS[1])["issues"][0]
    (dest / "plugins" / pkg.ARCHIVE).unlink()
    (dest / "projects/example.json").unlink()
    assert (
        main(
            [
                "preview",
                "--source",
                str(dest),
                "--output",
                str(target),
                "--host",
                "1",
                "--plugin-pin",
                pkg.PINS[1],
            ]
        )
        == 3
    )
    issues = install(dest, target, 1, plugin_pin=pkg.PINS[1])["issues"]
    assert {"缺少 projects/example.json", "缺少 plugins/" + pkg.ARCHIVE} <= set(issues)
    assert not target.exists()


def test_runtime_isolation(tmp_path, monkeypatch):
    path = tmp_path / "private"
    path.mkdir()
    monkeypatch.setenv("FT_UNRELATED", "not-inherited")
    monkeypatch.setenv("BLENDER_SYSTEM_SCRIPTS", "not-inherited")
    monkeypatch.setattr(Path, "is_file", lambda self: True)

    def launch(cmd, **kw):
        assert kw["cwd"] == path and kw["timeout"] <= 90
        env = kw["env"]
        assert "FT_UNRELATED" not in env and "BLENDER_SYSTEM_SCRIPTS" not in env
        assert env["HOME"] == str(path) and env["TMPDIR"] == str(path)
        assert env["BLENDER_USER_SCRIPTS"] == str(path / "scripts")
        assert Path(cmd[0]).is_absolute() and "--offline-mode" in cmd
        assert "--factory-startup" in cmd and "--disable-autoexec" in cmd
        raise subprocess.TimeoutExpired("blender", 75)

    monkeypatch.setattr(subprocess, "run", launch)
    with pytest.raises(ValueError, match="activate"):
        runtime._launch(path, "activate")


def test_external_change_during_probe_is_kept_outside_restored_target(
    tmp_path, monkeypatch
):
    a, ha = release(tmp_path, 1)
    b, hb = release(tmp_path, 2)
    target = tmp_path / "site"
    install(a, target, 1, apply=True, expected=ha)

    def changed(root, *args):
        (root / "new-user-file.txt").write_text("keep", "utf-8")
        return {}

    monkeypatch.setattr(runtime, "probe", changed)
    with pytest.raises(ValueError, match="已恢复旧目录.*interrupted"):
        install(
            b, target, 2, apply=True, expected=hb, previous=ha, plugin_pin=pkg.PINS[2]
        )
    assert digest(target / "manifest.json") == ha
    (retained,) = tmp_path.glob(".site.interrupted-*")
    assert (retained / "new-user-file.txt").read_text("utf-8") == "keep"
    assert not (target / "new-user-file.txt").exists()


def test_run_from_current_directory_obeys_install_lock(tmp_path, monkeypatch):
    bundle, expected = release(tmp_path, 1)
    target = tmp_path / "site"
    install(bundle, target, 1, apply=True, expected=expected)
    monkeypatch.chdir(target)
    out = tmp_path / "output"
    with _lock(target.parent), pytest.raises(BlockingIOError):
        run_plugin(".", out, 1, expected=expected, plugin_pin=pkg.PINS[1])
    assert not out.exists()


@pytest.mark.parametrize("previous", [False, True])
def test_late_write_at_failed_directory_rename_is_preserved(
    tmp_path, monkeypatch, previous
):
    a, ha = release(tmp_path, 1)
    b, hb = release(tmp_path, 2)
    target = tmp_path / "site"
    if previous:
        install(a, target, 1, apply=True, expected=ha)
    original_rename = Path.rename

    def late_write(path, destination):
        if path == target and digest(path / "manifest.json") == hb:
            (path / "last-edit.txt").write_text("keep", "utf-8")
        return original_rename(path, destination)

    def fail(*args):
        raise ValueError("复开失败")

    monkeypatch.setattr(Path, "rename", late_write)
    monkeypatch.setattr(runtime, "probe", fail)
    with pytest.raises(ValueError, match="复开失败.*interrupted"):
        install(
            b,
            target,
            2,
            apply=True,
            expected=hb,
            previous=ha if previous else None,
            plugin_pin=pkg.PINS[2],
        )
    (retained,) = tmp_path.glob(".site.interrupted-*")
    assert (retained / "last-edit.txt").read_text("utf-8") == "keep"
    assert target.exists() == previous
    if previous:
        assert digest(target / "manifest.json") == ha
        assert not (target / "last-edit.txt").exists()
