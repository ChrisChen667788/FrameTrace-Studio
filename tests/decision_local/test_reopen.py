"""Real loopback application, temporary projects and untrusted receipt counterexamples."""

import copy
import hashlib
import json

import pytest

from frametrace.decision_local import reopen
from tools import offline_image as image


def test_new_app_reads_all_three_generations(tmp_path, monkeypatch):
    home = tmp_path / "not-to-open"
    monkeypatch.setenv("FT_HOME", str(home))
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    stages = reopen.exercise(tmp_path, web=False)
    assert len(list(tmp_path.glob("work-*/workspace.sqlite"))) == 3
    assert not home.exists()
    assert sum(x["http_reads"] for x in stages.values()) == 90
    assert (
        stages["install"]["raw"]
        == stages["upgrade"]["raw"]
        == stages["rollback"]["raw"]
    )
    assert stages["rollback"]["manifest"] != stages["upgrade"]["manifest"]
    assert stages["install"]["manifest"] == stages["rollback"]["manifest"]


def test_no_partial_open(tmp_path):
    (_, _), (bundle, expected) = reopen.samples(tmp_path)
    scratch = tmp_path / "never-created"
    with pytest.raises(ValueError, match="摘要"):
        reopen.reopen(bundle, "0" * 64, 2, scratch)
    with pytest.raises(ValueError):
        reopen.reopen(bundle, expected, 1, scratch)
    for name in ("demo-01", "demo-29"):
        (bundle / "projects" / (name + ".json")).unlink()
    with pytest.raises(ValueError) as caught:
        reopen.reopen(bundle, expected, 2, scratch)
    assert "demo-01" in str(caught.value) and "demo-29" in str(caught.value)
    assert not scratch.exists()


def test_pinned_source_unchanged_on_existing_destination(tmp_path):
    (bundle, pin), _ = reopen.samples(tmp_path)
    scratch = tmp_path / "existing"
    scratch.mkdir()
    marker = scratch / "old"
    marker.write_text("keep")
    with pytest.raises(ValueError, match="空白工作区"):
        reopen.reopen(bundle, pin, 2, scratch)
    assert list(scratch.iterdir()) == [marker] and marker.read_text() == "keep"


def synthetic_package(root):
    archive = root / "runtime.tar"
    archive.write_bytes(b"test only")
    manifest = root / image.INDEX
    manifest.write_text(
        json.dumps(
            {
                "schema": image.SCHEMA,
                "id": "sha256:" + "3" * 64,
                "base": "sha256:" + "4" * 64,
                "arch": "arm64",
                "file": "runtime.tar",
                "archive_sha256": image.digest(archive),
                "bytes": 9,
                "lock_sha256": "1" * 64,
                "web_tree_sha256": "2" * 64,
            }
        )
    )
    return archive, manifest, image.digest(manifest)


@pytest.mark.parametrize("change", ["pin", "index", "content", "link", "missing"])
def test_changed_archive_never_calls_daemon(tmp_path, monkeypatch, change):
    tar, index, pin = synthetic_package(tmp_path)
    assert image.verify(tmp_path, pin)["arch"] == "arm64"
    if change == "pin":
        pin = "0" * 64
    elif change == "index":
        index.write_bytes(index.read_bytes() + b" ")
    elif change == "content":
        tar.write_bytes(b"TEST only")
    elif change == "missing":
        tar.unlink()
    else:
        tar.rename(tmp_path / "outside")
        tar.symlink_to(tmp_path / "outside")
    monkeypatch.setattr(
        image, "docker", lambda *a: pytest.fail("untrusted archive reached engine")
    )
    with pytest.raises(ValueError):
        image.restore(tmp_path, pin)


def test_untrusted_daemon_and_wrong_architecture(tmp_path, monkeypatch):
    _, _, pin = synthetic_package(tmp_path)
    monkeypatch.delenv("DOCKER_CONTEXT", raising=False)
    monkeypatch.setenv("DOCKER_HOST", "tcp://example.invalid")
    with pytest.raises(ValueError, match="本地"):
        image.restore(tmp_path, pin)
    monkeypatch.setattr(image, "local_daemon", lambda: "amd64")
    with pytest.raises(ValueError, match="架构"):
        image.restore(tmp_path, pin)
    monkeypatch.setattr(image, "local_daemon", lambda: "arm64")
    monkeypatch.setattr(image, "docker", lambda *a: "sha256:" + "8" * 64)
    with pytest.raises(ValueError, match="空白镜像库"):
        image.restore(tmp_path, pin)


WEB = {
    "index.html": "a" * 64,
    "assets/main.js": "b" * 64,
    "assets/main.css": "c" * 64,
}


def receipt():
    raw = {
        f"projects/demo-{i:02d}.json": hashlib.sha256(str(i).encode()).hexdigest()
        for i in range(1, 31)
    }
    stages = {}
    for k, v in (("install", 1), ("upgrade", 2), ("rollback", 1)):
        stages[k] = {
            "raw": raw.copy(),
            "projects": 30,
            "http_reads": 30,
            "executed_plugins": False,
            "config": {
                "schema": v,
                "theme": "dark" if v == 1 else "light",
                "locale": "zh",
            },
            "changed": ["config.json", *sorted(raw)]
            if k == "install"
            else ["config.json"],
            "web_sha256": "a" * 64,
            "web_files": WEB.copy(),
            "manifest": str(v) * 64,
            "project_differences": 0,
            "switch_ms": 300000,
            "total_ms": 301000,
        }
    return {
        "schema": "ft-reopen/1",
        "synthetic": True,
        "independent_acceptance": False,
        "machine": "aarch64",
        "version": "exercise",
        "uid": 65532,
        "runtime": "Linux",
        "interfaces": ["lo"],
        "stages": stages,
    }


def test_stale_or_unsafe_report_never_passes():
    good = receipt()
    image.validate_report(good, "arm64", image.web_pin(WEB))
    for field, value in (
        ("uid", 0),
        ("interfaces", ["eth0", "lo"]),
        ("independent_acceptance", True),
        ("runtime", "Darwin"),
        ("synthetic", False),
        ("machine", "x86_64"),
        ("version", ""),
    ):
        with pytest.raises(ValueError):
            image.validate_report({**good, field: value}, "arm64", image.web_pin(WEB))
    for field, value in (
        ("switch_ms", 300001),
        ("total_ms", 299999),
        ("total_ms", True),
        ("web_files", {**WEB, "assets/main.js": "0" * 64}),
        ("web_files", None),
        ("http_reads", 29),
        ("manifest", "4" * 64),
        ("changed", []),
        ("web_sha256", "0" * 64),
        ("project_differences", 1),
        ("executed_plugins", True),
        (
            "raw",
            {**good["stages"]["install"]["raw"], "projects/demo-08.json": "4" * 64},
        ),
    ):
        bad = copy.deepcopy(good)
        bad["stages"]["rollback"][field] = value
        with pytest.raises(ValueError):
            image.validate_report(bad, "arm64", image.web_pin(WEB))


def test_require_separate_cold_receipt_and_compare_actual_contents(tmp_path):
    _, index, pin = synthetic_package(tmp_path)
    meta = json.loads(index.read_text())
    meta["web_tree_sha256"] = image.web_pin(WEB)
    index.write_text(json.dumps(meta))
    pin = image.digest(index)
    row = {
        "manifest": pin,
        "image": meta["id"],
        "container": "7" * 64,
        "exit": 0,
        "network": "none",
        "read_only": True,
        "mounts": [],
        "independent_acceptance": False,
        "report": receipt(),
    }
    built = tmp_path / "first.json"
    built.write_text(json.dumps(row))
    received = tmp_path / "second.json"
    fresh = {**row, "container": "6" * 64, "cold": True, "prior_images": 0}
    received.write_text(json.dumps(fresh))
    assert image.compare(tmp_path, pin, built, received)["differences"] == 0
    for change in (
        {"cold": False},
        {"prior_images": 1},
        {"prior_images": False},
        {"container": "7" * 64},
        {"network": "bridge"},
    ):
        received.write_text(json.dumps({**fresh, **change}))
        with pytest.raises(ValueError):
            image.compare(tmp_path, pin, built, received)
    for stage in fresh["report"]["stages"].values():
        stage["raw"]["projects/demo-03.json"] = "0" * 64
    received.write_text(json.dumps(fresh))
    with pytest.raises(ValueError, match="跨环境"):
        image.compare(tmp_path, pin, built, received)


@pytest.mark.parametrize(
    "stage,field,value",
    [
        ("install", "changed", ["config.json"]),
        ("install", "total_ms", None),
        ("upgrade", "switch_ms", -1),
        ("upgrade", "switch_ms", "2"),
        ("upgrade", "total_ms", 0),
    ],
)
def test_verify_all_stage_timings_and_inventory(stage, field, value):
    data = receipt()
    data["stages"][stage][field] = value
    with pytest.raises(ValueError):
        image.validate_report(data, "arm64", image.web_pin(WEB))


@pytest.mark.parametrize("damage", ["none", "entry", "css", "chunk", "http"])
def test_verify_served_vite_tree(tmp_path, damage):
    files = {
        "index.html": b'<script src="/assets/start.js"></script><link href="/assets/site.css">',
        "assets/start.js": b'const files=["assets/chunk.js"];import("./gallery.js")',
        "assets/site.css": b"body{}",
        "assets/chunk.js": b"ok",
        "assets/gallery.js": b"ok",
    }
    (tmp_path / "assets").mkdir()
    for path, data in files.items():
        (tmp_path / path).write_bytes(data)
    missing = {"entry": "start.js", "css": "site.css", "chunk": "chunk.js"}
    if damage in missing:
        (tmp_path / "assets" / missing[damage]).unlink()

    def get(url):
        if damage == "http" and url == "/assets/gallery.js":
            return b"bad"
        return files[url[1:] or "index.html"]

    if damage == "none":
        assert reopen._read_web(tmp_path, get) == {
            k: hashlib.sha256(v).hexdigest() for k, v in files.items()
        }
    else:
        with pytest.raises(ValueError, match="工作台"):
            reopen._read_web(tmp_path, get)
