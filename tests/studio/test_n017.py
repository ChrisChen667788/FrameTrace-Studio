import pytest
from frametrace.studio_ops.n017 import *


def test_n017(fake_ctx):
    c = fake_ctx
    d = defaults(SPEC)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        for n, h in [
            ("a.txt", "hi"),
            ("b.md", "hi"),
            ("c.txt", ""),
            ("run.py", "pass"),
        ]:
            z.writestr(n, h)
    r = run(c, d | dict(source=b.getvalue(), source_name="u.zip"))["data"]["records"]
    assert (
        r[1]["duplicate"] == "a.txt" and not r[2]["sha256"] and r[3]["mode"] == "隔离"
    )
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("../a", "x")
    with pytest.raises(ValueError):
        inventory(b.getvalue(), "z.zip")
