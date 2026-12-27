import pytest
from frametrace.studio_ops import n082 as op
from frametrace.production import defaults


def test_event(dbctx):
    d = dict(defaults(op.SPEC), file=b'data: {"id":"e","type":"agent.message"}\n\n')
    assert op.run(dbctx, d)["data"]["new"] == 1
    assert op.run(dbctx, d)["data"]["new"] == 0
    a = op.run(
        dbctx,
        dict(
            d,
            file=b'{"data":[{"id":"e","type":"agent.message","content":["https://private"]}],"next_page":"yes"}',
        ),
    )
    assert (
        a["data"]["more"] and a["rows"][0]["内容版本"] == 2 and "private" not in str(a)
    )
    with pytest.raises(ValueError):
        op.run(dbctx, dict(d, sid="other"))
