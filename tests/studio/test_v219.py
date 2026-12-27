import pytest
from frametrace.studio_ops import v219 as op


def test_v219(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from frametrace.studio_ops import v209, v217, v218
    import zipfile, io
    from PIL import Image

    results = {"v209": v209.run(ctx, {"parts": v209.SAMPLE})}
    ctx.latest = results.get
    ctx.file = lambda _id, name: ctx.out / name
    b = io.BytesIO()
    Image.new("RGB", (80, 80), "blue").save(b, "PNG")
    results["v217"] = v217.run(
        ctx, dict(photo=b.getvalue(), rects=[[1, 1, 20, 20]], confirm=True)
    )
    results["v218"] = v218.run(ctx, dict(allow=["LEFT", "RIGHT"], confirm=True))
    d.update(
        receiver="收件A",
        checker="复核B",
        picture=results["v217"]["data"]["sha256"],
        shape=results["v218"]["data"]["sha256"],
        consent=True,
    )
    assert not op.run(ctx, d)["data"]["signed"]
    with zipfile.ZipFile(ctx.out / "appearance.zip") as z:
        assert set(z.namelist()) == {
            "redacted.png",
            "envelope.step",
            "receipt.json",
        } and b"LEFT" not in z.read("envelope.step")
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, consent=False))
    with pytest.raises(ValueError):
        op.run(ctx, dict(d, picture="1" * 64))
    results["v209"]["data"]["sha256"] = "0" * 64
    with pytest.raises(ValueError):
        op.run(ctx, d)
