import pytest
from frametrace.studio_ops import n096 as op
from frametrace.production import defaults


def test_machine(fake_ctx, monkeypatch):
    d = defaults(op.SPEC)
    assert op.run(fake_ctx, d)["data"]["frames"] == 25
    monkeypatch.setattr(op.shutil, "which", lambda arg: None)
    with pytest.raises(ValueError):
        op.run(fake_ctx, d)
