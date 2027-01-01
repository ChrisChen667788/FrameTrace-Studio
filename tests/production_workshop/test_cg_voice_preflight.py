import json

import pytest

from tools import cg_voice_preflight as check


@pytest.mark.parametrize("provider", ["minimax", "moss_api"])
def test_catalog_only(monkeypatch, provider):
    class Connection:
        status = 200

        def __init__(self, host, **kw):
            assert host == check.CATALOG[provider][1]

        def request(self, method, path, body, headers):
            assert (method, path) == check.CATALOG[provider][2:]
            assert headers["Authorization"] == "Bearer sample"
            assert body is None or json.loads(body) == {"voice_type": "system"}

        def getresponse(self):
            return self

        def read(self, n):
            return json.dumps(
                {
                    "base_resp": {"status_code": 0},
                    "system_voice": [{"voice_id": "male-qn-qingse"}],
                    "data": [{"id": "test"}],
                    "unused": "sample",
                }
            ).encode()

        def close(self):
            pass

    monkeypatch.setattr(check.http.client, "HTTPSConnection", Connection)
    info = check.catalog(provider, "sample")
    assert not info["synthesis_verified"] and info["catalog_size_observed"] == 1
    assert "sample" not in json.dumps(info)
    Connection.status = 302
    with pytest.raises(ValueError):
        check.catalog(provider, "sample")
    with pytest.raises(ValueError):
        check.catalog(provider, "sample\n")


def test_script_mismatch(tmp_path, monkeypatch):
    first = tmp_path / "01"
    first.mkdir()
    (first / "plan.json").write_text(
        '{"brief":{},"subject":{"cue":"review-1","spoken":"试音"}}'
    )
    (first / "spoken.txt").write_text("不同")
    monkeypatch.setattr(check, "plan", lambda brief: check.read(first / "plan.json"))
    with pytest.raises(ValueError, match="同稿"):
        check.inventory(tmp_path)
