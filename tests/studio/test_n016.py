import pytest
from frametrace.studio_ops.n016 import *


def test_n016(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.vault import backup
    from frametrace.projects import sample
    from frametrace.store import Store
    import sqlite3

    root = c.store.root.parent
    assert run(c, d)["rows"][0]["孔数"] == 8
    for i in range(20):
        p = sample(["flange", "heat", "panel"][i % 3])
        p.title = f"样本{i}"
        with sqlite3.connect(c.store.root / "workspace.sqlite") as db:
            db.execute("update revision set body=?", (p.model_dump_json(),))
            for k in ["knowledge", "asset", "voice", "shot", "edge"]:
                db.execute("drop table if exists ft8_" + k)
        z = root / f"vault{i}.zip"
        backup(c.store.root, z)
        dest = root / f"migration{i}"
        bad = root / "bad.zip"
        bad.write_bytes(z.read_bytes()[:91])
        import zipfile

        with pytest.raises((ValueError, zipfile.BadZipFile)):
            migrate(bad, dest)
        assert not dest.exists()
        assert migrate(z, dest)[0]["v"] == 1
        copy = Store(dest)
        assert copy.read(c.pid) == c.store.read(c.pid) == (1, p)
        copy.close()
        with pytest.raises(ValueError):
            migrate(z, dest)
