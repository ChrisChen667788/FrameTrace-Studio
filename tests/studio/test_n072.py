import pytest
from frametrace.studio_ops.n072 import *
from frametrace.projects import sample
from frametrace.production import defaults


def test_n072(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    f = c.out / "t.zip"
    m = dict(
        role="学员",
        files={
            k: hashlib.sha256(b"x").hexdigest() for k in ("player.zip", "practice.html")
        },
    )
    with zipfile.ZipFile(f, "w") as z:
        for k in m["files"]:
            z.writestr(k, "x")
        z.writestr("manifest.json", compact(m))
    with zipfile.ZipFile(f) as z:
        validate(z, m)
        with pytest.raises(ValueError):
            validate(z, m | {"role": "制作交接"})
