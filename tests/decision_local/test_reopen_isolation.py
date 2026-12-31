"""Disposable readback must not consult another workbench or import extra projects."""

import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path

import pytest

from frametrace.decision_local import migration, reopen
from frametrace.decision_local.files import emit
from frametrace.projects import sample
from frametrace.store import Store


@pytest.fixture
def single(tmp_path):
    incoming = tmp_path / "incoming"
    (incoming / "projects").mkdir(parents=True)
    emit(incoming / "config.json", {"schema": 1, "theme": "dark", "locale": "zh"})
    emit(incoming / "projects/only.json", sample("heat").model_dump(mode="json"))
    bundle = tmp_path / "release"
    result = migration.export(
        incoming, bundle, {"projects": ["only"], "dependencies": []}
    )
    return bundle, result["manifest"]


def test_clean_process_ignores_unrelated_pointer_and_reads_only_the_bundle(
    single, tmp_path
):
    root, pin = single
    scratch = tmp_path / "clean"
    home = tmp_path / "unrelated-home"
    pointer = tmp_path / "missing-pointer"
    # A fresh process guarantees the default app has not yet been imported.
    script = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from frametrace.decision_local import reopen
pointer = os.environ["FT_POINTER"]
assert "frametrace.app" not in sys.modules
result = reopen.reopen(Path(sys.argv[2]), sys.argv[3], 1, Path(sys.argv[4]))
assert os.environ["FT_POINTER"] == pointer
assert result["projects"] == result["http_reads"] == 1
"""
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-I",
            "-c",
            script,
            str(Path(__file__).resolve().parents[2]),
            str(root),
            pin,
            str(scratch),
        ],
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(tmp_path),
            "FT_HOME": str(home),
            "FT_POINTER": str(pointer),
            "FT_DEMO_BUILDS": "manual",
        },
        check=True,
        timeout=120,
    )
    assert not home.exists() and not pointer.exists()
    with closing(sqlite3.connect(scratch / "workspace.sqlite")) as db:
        assert db.execute("select v from revision").fetchall() == [(1,)]
        assert db.execute("select count(*) from build").fetchone() == (0,)


def test_normal_store_still_seeds_manual_examples(tmp_path):
    with closing(Store(tmp_path / "ordinary", build_samples=False)) as store:
        assert len(store.listing()) == 3


def test_never_stage_beside_originals_or_through_a_broken_link(single, tmp_path):
    root, pin = single
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "not-created", target_is_directory=True)
    for path in (root / "scratch", link):
        with pytest.raises(ValueError, match="工作区"):
            reopen.reopen(root, pin, 1, path)
        assert not path.exists()


def test_no_unlisted_revision(single, tmp_path, monkeypatch):
    root, pin = single
    create = Store.create

    def duplicate(self, project):
        create(self, project)
        return create(self, project)

    monkeypatch.setattr(Store, "create", duplicate)
    with pytest.raises(ValueError, match="临时库修订"):
        reopen.reopen(root, pin, 1, tmp_path / "scratch")


@pytest.mark.parametrize(
    "fault",
    ["extra", "missing", "duplicate", "archived", "wrong_title", "wrong_revision"],
)
def test_api_index_must_match_every_registered_project(monkeypatch, fault):
    entries = {
        name: (name + ".json", {"title": name, "kind": "film"}) for name in ("p", "q")
    }
    listing = [
        {"pid": pid, "v": 1, "archived": False, **body}
        for pid, (_, body) in entries.items()
    ]
    if fault == "extra":
        listing.append({**listing[0], "pid": "other"})
    elif fault == "missing":
        listing.pop()
    elif fault == "duplicate":
        listing[1] = listing[0].copy()
    elif fault == "archived":
        listing[0]["archived"] = True
    elif fault == "wrong_title":
        listing[0]["title"] = "other"
    else:
        listing[0]["v"] = True

    @contextmanager
    def server(scratch):
        def get(url):
            assert url == "/api/projects"
            return json.dumps(listing)

        yield get

    monkeypatch.setattr(reopen, "_stage", lambda *a: ({}, entries))
    monkeypatch.setattr(reopen, "_workbench", server)
    with pytest.raises(ValueError, match="项目列表"):
        reopen.reopen(None, None, 1, None)
