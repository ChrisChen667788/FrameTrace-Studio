import pytest
from frametrace.studio_ops import n081 as op
from frametrace.production import defaults
import sqlite3
from frametrace.enterprise8 import ark


def test_client(fake_ctx):
    d = defaults(op.SPEC)
    assert op.run(fake_ctx, d)["data"]["sent"] is False
    with pytest.raises(ValueError):
        op.run(fake_ctx, dict(d, prompt="https://private"))
    db = sqlite3.connect(":memory:")
    seen = []

    def call(m, path, payload=None):
        seen.append(path)
        if len(seen) == 1:
            raise TimeoutError
        if m == "GET":
            return dict(data=[dict(id="S", **body["create"])])
        return dict(data=[dict(id="E")])

    body = ark.plan("j", "title", "prompt")
    send = lambda: ark.transact(db, "j", body, 20, 40, call)
    with pytest.raises(TimeoutError):
        send()
    with pytest.raises(ValueError):
        send()
    ark.recover(db, "j", call)
    assert send() == send() == ("accepted", "S", "E") and len(seen) == 3
    with pytest.raises(ValueError):
        ark.transact(db, "k", ark.plan("k", "t", "p"), 21, 40, call)
    with pytest.raises(ValueError):
        list(ark.pages(lambda *_: dict(data=[], next_page="a"), "/sessions"))
