import pytest
from frametrace.studio_ops import n092 as op
from frametrace.production import defaults


def test_devices(fake_ctx):
    d = defaults(op.SPEC)
    r = d["events"][0]
    d["events"] = [
        dict(r, lang=l, id=str(i), actual=g, goal=g)
        for i, g in enumerate(["ASK"] * 10 + ["STOP"] * 10 + ["X"] * 30)
        for l in ("zh", "en")
    ]
    assert op.run(fake_ctx, d)["data"]["passed"]
    d["events"][0]["write"] = True
    assert not op.run(fake_ctx, d)["data"]["passed"]
    d["events"].append(r)
    d["events"].append(r)
    with pytest.raises(ValueError):
        op.run(fake_ctx, d)


def test_navigation_does_not_write(dbctx):
    from frametrace.app import create_app
    from fastapi.testclient import TestClient

    with TestClient(
        create_app(dbctx.store.root), headers={"x-frametrace": "local"}
    ) as c:
        url = f"/api/changes/{dbctx.pid}/1/suggest"
        assert not c.post(url, json={"text": "停止，检查装配干涉"}).json()["choices"]
        assert (
            c.post(url, json={"text": "查看收件指纹"}).json()["choices"][0]["id"]
            == "v101"
        )
        assert not c.get(f"/api/studio/{dbctx.pid}/1/history").json()
