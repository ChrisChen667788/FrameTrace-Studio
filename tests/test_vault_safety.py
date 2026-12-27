"""Isolated workspace fixtures. Never open a production database."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from zipfile import ZipFile

import pytest

from frametrace import vault


def digest(buf):
    return sha256(buf).hexdigest()


def snapshot(root, kind="film"):
    pid = "a" * 32
    base = root / pid
    out = base / "1"
    out.mkdir(parents=True)
    (base / "assets").mkdir()
    asset = digest(b"image") + ".png"
    (base / "assets" / asset).write_bytes(b"image")
    main = "movie.mp4" if kind == "film" else "model.step"
    items = {main: b"master", "project.json": b"{}"}
    for key, buf in items.items():
        (out / key).write_bytes(buf)
    (out / "sha256.json").write_text(
        json.dumps({key: digest(buf) for key, buf in items.items()})
    )
    with ZipFile(out / "bundle.zip", "w") as z:
        for name in [*items, "sha256.json"]:
            z.write(out / name, name)
    # Alpha.1 has no desk_notes or newer media sidecars.
    if kind == "film":
        p = dict(kind=kind, shots=[{"asset": asset}])
        checksum = digest(b"master")
    else:
        p = dict(kind=kind, reference=asset)
        checksum = {main: digest(b"master")}
    with closing(sqlite3.connect(root / "workspace.sqlite")) as db, db:
        db.executescript("""
            create table revision(pid text, v int, body text);
            create table build(pid text, v int, status text, report text);
        """)
        db.execute("insert into revision values(?,1,?)", (pid, json.dumps(p)))
        db.execute("insert into revision values(?,2,?)", (pid, json.dumps(dict(kind=kind))))
        db.execute("insert into build values(?,1,'ready',?)", (pid, json.dumps({"sha256": checksum})))
    return base, main, asset


@pytest.mark.parametrize("kind", ["film", "cad"])
def test_vault_checks_history(tmp_path, kind):
    root = tmp_path / "source"
    folder, main, asset = snapshot(root, kind)
    archive = tmp_path / "vault.zip"
    vault.backup(root, archive)
    vault.restore(archive, tmp_path / "restored")
    archive.unlink()
    for target in [
        folder / "assets" / asset,
        folder / "1" / main,
        folder / "1" / "bundle.zip",
        folder / "1" / "project.json",
    ]:
        content = target.read_bytes()
        target.unlink()
        with pytest.raises(ValueError, match=target.name):
            vault.backup(root, archive)
        assert not archive.exists()
        if target.name != "bundle.zip":
            target.write_bytes(b"changed")
            with pytest.raises(ValueError, match=target.name):
                vault.backup(root, archive)
            assert not archive.exists()
        target.write_bytes(content)


def test_vault_checks_draft_assets(tmp_path):
    root = tmp_path / "source"
    folder, _, _ = snapshot(root)
    name = digest(b"only in a draft") + ".mp4"
    with closing(sqlite3.connect(root / "workspace.sqlite")) as db, db:
        db.execute("create table desk_notes(pid text, v int, type text, data text)")
        db.execute("insert into desk_notes values(?,2,'draft',?)", (
            folder.name, json.dumps({"data": {"shots": [{"asset": name}]}})
        ))
    with pytest.raises(ValueError, match=name):
        vault.backup(root, tmp_path / "backup.zip")


def test_vault_rejects_preexisting_incomplete_archive(tmp_path):
    root = tmp_path / "source"
    folder, main, _ = snapshot(root)
    (folder / "1" / main).unlink()
    archive = tmp_path / "legacy.zip"
    files = {}
    with ZipFile(archive, "w") as z:
        for path in root.rglob("*"):
            if path.is_file():
                key = path.relative_to(root).as_posix()
                files[key] = digest(path.read_bytes())
                z.write(path, key)
        z.writestr(vault.META, json.dumps(dict(format="ft-vault/1", projects=1, files=files)))
    with pytest.raises(ValueError, match=main):
        vault.verify(archive)
    with pytest.raises(ValueError, match=main):
        vault.restore(archive, tmp_path / "restored")
    assert not (tmp_path / "restored").exists()
