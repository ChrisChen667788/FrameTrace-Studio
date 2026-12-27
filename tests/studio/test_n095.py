import pytest
from frametrace.studio_ops import n095 as op
from frametrace.production import defaults
import io, zipfile


def test_inventory(fake_ctx):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("LICENSE.md", "example")
        z.writestr(".env", "sensitive")
    d = dict(defaults(op.SPEC), archive=b.getvalue())
    a = op.run(fake_ctx, d)["data"]
    assert (
        a["licenses"] == 1
        and a["risks"] == 1
        and "sensitive" not in (fake_ctx.out / "inventory.json").read_text()
    )
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, archive=b""))
