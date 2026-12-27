import pytest

from frametrace.studio_ops import v304 as op


def test_scene_4(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    import json

    data = dict(
        asset={"version": "2.0"},
        meshes=[dict(primitives=[dict(attributes={"POSITION": 0})])],
        accessors=[dict(min=[0, 0, 0], max=[1, 1, 1], count=8, type="VEC3")],
        images=[dict(uri="absent.png")],
    )
    report = op.run(ctx, dict(model=json.dumps(data).encode(), source="Tripo 毛坯"))
    assert not report["data"]["measured"] and report["data"]["external"] == [
        "images[0]"
    ]
    with pytest.raises(ValueError):
        op.inspect(b"glTFbad")
