import pytest
from frametrace.studio_ops.n010 import *


def test_n010(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.app import create_app
    from fastapi.testclient import TestClient
    from frametrace.studio_ops import v102

    raw = b"original"
    h = hashlib.sha256(raw).hexdigest()
    folder = c.store.root / c.pid / "assets"
    folder.mkdir(exist_ok=True, parents=True)
    (folder / (h + ".png")).write_bytes(raw)
    with TestClient(create_app(c.store.root), headers={"x-frametrace": "local"}) as cli:
        url = f"/api/p/{c.pid}/ref/{h}.png"
        assert cli.get(url).content == raw
        assert cli.get(url + "?audience=external").status_code == 403
        v102.run(c, dict(hash=h, action="允许展示", proof="ok", until="2099-12-31"))
        assert cli.get(url + "?audience=external").content == raw
        v102.run(c, dict(hash=h, action="撤回", proof="stop"))
        assert cli.get(url).status_code == 403
        assert len(run(c, d | dict(denied=True))["rows"]) == 2
