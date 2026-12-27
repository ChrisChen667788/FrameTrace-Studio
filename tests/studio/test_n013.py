import pytest
from frametrace.studio_ops.n013 import *


def test_n013(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert run(c, d) == run(c, d)
    with c.store.tx() as db:
        assert db.execute("select count(*) from ft8_asset").fetchone()[0] == 1
        db.execute("update ft8_asset set payload='{}'")
    with pytest.raises(ValueError):
        run(c, d)
