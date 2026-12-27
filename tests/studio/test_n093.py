import pytest
from frametrace.studio_ops import n093 as op
from frametrace.vault import backup
import hashlib


def test_migration(dbctx, tmp_path):
    p = tmp_path / "a.zip"
    backup(dbctx.store.root, p)
    blob = p.read_bytes()
    d = dict(archive=blob, trusted=True, sha=hashlib.sha256(blob).hexdigest())
    assert op.run(dbctx, d)["data"]["writes"] == 1
    assert dbctx.store.read(dbctx.pid)[0] == 1
    with pytest.raises(ValueError):
        op.run(dbctx, dict(d, sha="0" * 64))
