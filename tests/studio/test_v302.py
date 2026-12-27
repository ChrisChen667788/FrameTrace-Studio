import pytest

from frametrace.studio_ops import v302 as op


def test_scene_2(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    from PIL import Image

    folder = ctx.root
    path = ctx.out / "test.mp4"
    with pytest.raises(ValueError):
        op.video(folder, path, 2, 64)
    for n in [1, 2]:
        Image.new("RGB", (64, 36), (120 * n, 50, 10)).save(folder / f"view_{n:04d}.png")
    assert op.video(folder, path, 2, 64)["nb_read_frames"] == "2"
    with pytest.raises(ValueError):
        op.verify(path, 3, 64)
