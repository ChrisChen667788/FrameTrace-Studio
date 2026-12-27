import pytest
from frametrace.studio_ops import v419 as m
from frametrace.studio_ops.v418 import archive
from frametrace.package import digest
import zipfile


def test_receive(fake_ctx):
    f = fake_ctx.root / "fake"
    f.write_bytes(b"[]")
    z = fake_ctx.root / "full.zip"
    key = archive(
        z,
        dict.fromkeys(m.REQUIRED, f),
        dict(source=False, main=digest(f), quiz=m.media._key([])),
    )
    d = dict(package=z.read_bytes(), manifest=key)
    assert m.run(fake_ctx, d)["data"]["complete"]
    with pytest.raises(ValueError):
        m.run(fake_ctx, dict(d, manifest="0" * 64))
    partial = fake_ctx.root / "partial.zip"
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(partial, "w") as dst:
        for n in src.namelist():
            if n != "extra.mp4":
                dst.writestr(n, src.read(n))
    report = m.run(fake_ctx, dict(d, package=partial.read_bytes()))["data"]
    assert (
        report["main"]
        and not report["complete"]
        and report["status"]["extra.mp4"] == "缺失"
    )
    with zipfile.ZipFile(partial, "a") as dst:
        dst.writestr("../x", "")
    with pytest.raises(ValueError):
        m.run(fake_ctx, dict(d, package=partial.read_bytes()))
