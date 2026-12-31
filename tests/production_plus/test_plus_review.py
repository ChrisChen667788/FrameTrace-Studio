"""Offline review pages and the 101–250 worksheet must not share records."""

import base64
import json

import pytest

from frametrace.production_plus.packages import verify
from tools import lab_intake, plus_review


def test_plan_and_self_contained_pack(tmp_path, capsys):
    page = tmp_path / "offline.html"
    assert plus_review.main(["pack", "--out", str(page)]) == 0
    report = json.loads(capsys.readouterr().out)
    html = page.read_text()
    assert "connect-src 'none'" in html and "%%PAYLOAD%%" not in html
    data = json.loads(html.split('id="payload">', 1)[1].split("</script>", 1)[0])
    assert report["scope"] == data["scope"] == plus_review.scope()
    assert data["scope"]["catalog"] != lab_intake.scope()["catalog"]
    assert [row["step"] for row in data["items"]] == list(range(251, 401))
    for row in data["items"]:
        result = verify(base64.b64decode(row["bundle"], validate=True), row["pin"])
        assert result["catalog_matches"] and result["step"] == row["step"]
        assert result["independent_acceptance"] is False
        assert row["external"] and row["role"] and row["rollback"]


def test_import_does_not_cross_batch(tmp_path, capsys):
    record = {
        "status": "missing",
        "checks": dict.fromkeys(lab_intake.BLOCKS, False),
        "hash": "",
        "notes": "未提供现场材料",
        "reviewer": "",
        "environment": "",
        "reference": "",
        "seconds": 10,
    }
    doc = {
        "format": plus_review.SCHEMA,
        "scope": plus_review.scope(),
        "records": {"400": record},
        "independent_acceptance": False,
    }
    path = tmp_path / "review.json"
    path.write_bytes(plus_review.core.encode(doc))
    assert plus_review.main(["inspect", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["observations"]["missing"] == 1
    with pytest.raises(ValueError):
        lab_intake.check_submission(doc)
    for update in [
        {"scope": lab_intake.scope()},
        {"records": {"250": record}},
        {"independent_acceptance": True},
    ]:
        path.write_bytes(plus_review.core.encode(doc | update))
        assert plus_review.main(["inspect", str(path)]) == 2
