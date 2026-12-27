from frametrace.studio_ops import v210 as op


def test_v210(fake_ctx):
    ctx = fake_ctx
    d = {f["key"]: f["default"] for f in op.SPEC["fields"]}
    assert not op.run(ctx, d)["data"]["pairs"]
    b = dict(id="B", part="B", tube=[20, 10, 10], xyz=[0, 0, 0])
    s = dict(id="S", part="S", tube=[8, 0, 10], xyz=[0, 0, 0])
    assert not op.run(ctx, {"parts": [b, s]})["data"]["pairs"]
    assert op.run(ctx, {"parts": [b, dict(s, xyz=[4, 0, 0])]})["data"]["pairs"] == [
        ["B", "S"]
    ]
    p = d["parts"][0]
    assert (
        op.run(ctx, {"parts": [p, dict(p, id="copy", xyz=[0, 0, 0])]})["rows"][0][
            "相交 mm³"
        ]
        == 180 * 96 * 6
    )
