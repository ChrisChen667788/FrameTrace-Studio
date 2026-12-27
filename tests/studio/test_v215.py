import pytest
from frametrace.studio_ops import v215 as op


def test_v215(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from .test_v214 import op as dial

    assert op.run(ctx, d)["data"]["actual"] == 5
    assert not op.run(ctx, dict(d, value=2))["data"]["accepted"]
    for v in (0, 10):
        assert op.run(
            ctx, dict(d, value=v, tip=dial.settings(dict(d, value=v))[0]["tip"])
        )["data"]["accepted"]
    for xy in [[400, 400], [400, 675]]:
        with pytest.raises(ValueError):
            op.run(ctx, dict(d, tip=xy))
