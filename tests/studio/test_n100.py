import pytest
from frametrace.studio_ops import n100 as op
import io, zipfile, json, hashlib


def test_release(fake_ctx):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("README.md", "safe")
    data = b.getvalue()

    def log(i, status="pass"):
        return json.dumps(
            dict(
                run=i,
                start=f"2026-01-0{i}T10:00Z",
                end=f"2026-01-0{i}T11:00Z",
                platform="mac",
                build=hashlib.sha256(data).hexdigest(),
                scope="core",
                dependencies="a" * 64,
                tests=[dict(id="a", status=status)],
            )
        ).encode()

    d = dict(archive=data, first=log(1), second=log(2), owner="A", scope="core")
    assert op.run(fake_ctx, d)["data"]["gate"] == "限本机"
    assert op.run(fake_ctx, dict(d, second=log(2, "fail")))["data"]["gate"] == "延后"
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, second=log(3)))


def test_history_and_exports_after_revocation(dbctx):
    from frametrace.app import create_app
    from fastapi.testclient import TestClient
    from frametrace.studio_ops import v102

    c = dbctx
    with TestClient(
        create_app(c.store.root), headers={"x-frametrace": "local"}
    ) as client:
        url = f"/api/studio/{c.pid}/1"
        r = client.post(url + "/run/v100", json={}).raise_for_status().json()
        detail = url + "/runs/" + r["rid"]
        file = detail + "/brief.md"
        assert client.get(file).status_code == 200
        v102.run(c, dict(hash=r["files"][0]["sha256"], action="撤回", proof="受限"))
        assert client.get(file).status_code == 403
        assert client.get(detail).status_code == 422
        denied = (
            client.post(url + "/run/n010", json={"denied": True})
            .raise_for_status()
            .json()
        )
        assert denied["result"]["rows"][0]["文件"] == file
        assert client.get(url + "/runs/" + denied["rid"]).status_code == 200


def test_only_get_downloads_intercepted():
    from types import SimpleNamespace
    from frametrace.egress8 import outgoing

    for method, path in [
        ("POST", "/api/handoff/p/1/issues"),
        ("POST", "/api/handoff/p/1/review/1/revoke"),
        ("GET", "/api/handoff/p/1"),
        ("POST", "/api/industrial/measure"),
    ]:
        assert (
            outgoing(
                None,
                SimpleNamespace(
                    method=method,
                    url=SimpleNamespace(path=path),
                    path_params={"pid": "p", "v": 1},
                ),
            )
            is None
        )


def test_proposal_cancel_and_stale(dbctx):
    from frametrace.changes8 import issue, finish

    c = dbctx
    p = c.project.model_copy(update=dict(title="临时"))
    for case in ["cancel", "expire", "tamper"]:
        t = issue(c.store, c.pid, 1, p)["token"]
        if case == "cancel":
            finish(c.store, c.pid, 1, t, "cancel")
        elif case == "expire":
            with c.store.tx() as db:
                db.execute("update proposal8 set until=0")
        else:
            with c.store.tx() as db:
                db.execute("update proposal8 set signature='invalid'")
        with pytest.raises(ValueError):
            finish(c.store, c.pid, 1, t, "accept")
    assert c.store.read(c.pid)[0] == 1
