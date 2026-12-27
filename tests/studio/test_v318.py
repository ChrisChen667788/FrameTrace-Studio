import pytest

from frametrace.studio_ops import v318 as op


def test_scene_18(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    c = dict(start=1, end=3, word="主孔", k=0)
    p = ctx.project.params
    frames = op.get(ctx)["track"][:4]
    ctx.latest = lambda k: {"data": dict(track=frames)} if k == "v300" else None
    r = op.run(ctx, d | dict(cues=[c]))
    assert r["data"]["width"] == 960
    with op.zipfile.ZipFile(ctx.out / "layers.zip") as z:
        assert (
            z.read("cue_0000.png") == z.read("cue_0003.png") != z.read("cue_0002.png")
        )
    for bad in [[c, c], [c | dict(end=6)], [c | dict(k=9)]]:
        with pytest.raises(ValueError):
            op.validate(bad, p, frames)
