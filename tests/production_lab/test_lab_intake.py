"""Offline worksheets carry local examples and observations only."""

import base64
import io
import json
import re
from hashlib import sha256
from zipfile import ZipFile

import pytest

from tools import lab_intake as intake


def test_pack_embeds_all_examples_without_overwriting(tmp_path, capsys):
    dest = tmp_path / "复核.html"
    args = ["pack", "--out", str(dest)]
    assert intake.main(args) == 0
    receipt = json.loads(capsys.readouterr().out)
    page = dest.read_bytes()
    assert receipt["sha256"] == sha256(page).hexdigest()
    assert receipt["count"] == 150
    assert receipt["independent_acceptance"] is False
    html = page.decode()
    assert "%%PAYLOAD%%" not in html
    assert "default-src 'none'" in html and "connect-src 'none'" in html
    assert not re.search(
        r"<(?:script|link|img|video)\b[^>]*\s(?:src|href)=", html, re.IGNORECASE
    )
    body = html.split('id="payload">', 1)[1].split("</script>", 1)[0]
    assert "<" not in body
    payload = json.loads(body)
    assert payload["format"] == intake.SCHEMA
    assert payload["scope"] == receipt["scope"] == intake.scope()
    assert any("part.glb" in item["attachments"] for item in payload["items"])
    for step, item in zip(range(101, 251), payload["items"], strict=True):
        report = item["report"]
        assert item["step"] == report["step"] == step
        assert item["inputs"] == intake.registry()[step].example
        assert report["independent_acceptance"] is report["published"] is False
        assert report["scope"] == "local" and item["external"]
        attachments = item["attachments"]
        assert set(attachments) == {f["name"] for f in report["files"]}
        for file in report["files"]:
            raw = base64.b64decode(attachments[file["name"]], validate=True)
            assert sha256(raw).hexdigest() == file["sha256"]
        with ZipFile(io.BytesIO(base64.b64decode(item["bundle"], validate=True))) as z:
            case = tmp_path / str(step)
            assert set(z.namelist()) == {
                "input.json",
                "result.json",
                "manifest.json",
                *attachments,
            }
            z.extractall(case)
            assert intake.verify(case, item["pin"])["catalog_matches"]
            assert z.read("input.json") == item["original"]["inputs"].encode()
            assert z.read("result.json") == item["original"]["outputs"].encode()
            assert json.loads(z.read("result.json")) == report
    dest.write_bytes(b"original")
    assert intake.main(args) == 2
    assert capsys.readouterr().err and dest.read_bytes() == b"original"


@pytest.fixture
def submission():
    record = {
        "status": "pass",
        "reviewer": "演练员",
        "environment": "离线演练",
        "notes": "复算与示例一致",
        "reference": "sample.txt",
        "hash": sha256(b"sample").hexdigest(),
        "seconds": 12,
        "checks": dict.fromkeys(intake.BLOCKS, True),
    }
    return {
        "format": intake.SCHEMA,
        "scope": intake.scope(),
        "records": {"101": record},
        "independent_acceptance": False,
    }


def test_inspect_counts_observations_only(submission, tmp_path, capsys):
    records = submission["records"]
    for key, status in [("134", "issue"), ("249", "missing"), ("250", "draft")]:
        records[key] = dict(records["101"], status=status, hash="", notes="需补材料")
    summary = intake.check_submission(submission)
    assert summary["records"] == 4 and summary["unstarted"] == 146
    assert summary["observations"] == {"draft": 1, "pass": 1, "issue": 1, "missing": 1}
    assert summary["independent_acceptance"] is False
    path = tmp_path / "复核.json"
    path.write_text(json.dumps(submission), encoding="utf-8")
    assert intake.main(["inspect", str(path)]) == 0
    assert json.loads(capsys.readouterr().out) == summary
    submission["independent_acceptance"] = True
    path.write_text(json.dumps(submission), encoding="utf-8")
    assert intake.main(["inspect", str(path)]) == 2
    captured = capsys.readouterr()
    assert captured.err and not captured.out


@pytest.mark.parametrize("key", ["100", "251", "1０1"])
def test_reject_unregistered_or_aliased_step(submission, key):
    submission["records"][key] = submission["records"]["101"]
    with pytest.raises(ValueError):
        intake.check_submission(submission)


@pytest.mark.parametrize(
    "edit",
    [
        {"seconds": True},
        {"hash": ""},
        {"reviewer": " "},
        {"environment": ""},
        {"status": "approved"},
        {"hash": "z" * 64},
        {"reference": " "},
        {"checks": dict.fromkeys(intake.BLOCKS, False)},
        {"checks": dict.fromkeys(intake.BLOCKS, 1)},
        {"status": "issue", "notes": " "},
        {"status": "missing", "notes": ""},
        {"independent_acceptance": True},
    ],
)
def test_reject_invalid_observation(submission, edit):
    submission["records"]["101"].update(edit)
    with pytest.raises(ValueError):
        intake.check_submission(submission)


@pytest.mark.parametrize("key", ["catalog", "plan"])
def test_reject_stale_scope(submission, key):
    submission["scope"][key] = "0" * 64
    with pytest.raises(ValueError):
        intake.check_submission(submission)
