import pytest

from frametrace.studio_ops import v319 as op


def test_scene_19(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    import json

    from PIL import Image

    from frametrace.studio_ops import v302, v318

    frames = op.get(ctx)["track"][:4]
    for i in range(1, 5):
        Image.new("RGB", (960, 540), "gray").save(ctx.root / f"view_{i:04d}.png")
    clip = ctx.root / "shot.mp4"
    video = v302.video(ctx.root, clip, 4, 960)
    ctx.report = {"sha256": {"model.glb": "a"}}
    saved = {
        "v300": {"data": {"track": frames}},
        "v302": {
            "data": dict(
                track=frames,
                mesh_sha256="a",
                sha256=op.digest(clip.read_bytes()),
                video=video,
                finish="钛银",
                key=[],
                power=300,
                rough=0.3,
            )
        },
    }
    ctx.latest = lambda k: saved.get(k)
    ctx.file = lambda k, n: ctx.out / n if k == "v318" else ctx.root / n
    saved["v318"] = v318.run(
        ctx, dict(cues=[dict(start=1, end=3, word="中心", k=0)], width="960")
    )
    r = op.run(ctx, d)
    assert r["data"]["files"]["review.mp4"] != op.digest(clip.read_bytes())
    with op.zipfile.ZipFile(ctx.out / "review.zip") as z:
        assert json.loads(z.read("camera.json"))["review_only"]
    saved["v318"]["data"]["track"] = frames[1:]
    with pytest.raises(ValueError):
        op.run(ctx, d)
