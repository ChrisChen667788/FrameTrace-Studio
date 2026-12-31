"""Synthetic receipts only. Neither credential lookup nor network access is needed."""

import json
import socket
from hashlib import sha256

import pytest

from frametrace.pipeline_registry import Registry
from frametrace.pipeline_registry.guard import encoded, read_json
from frametrace.pipeline_registry.migration import Sources, main, review
from tests.pipeline_registry.migration_benchmark import sample


def test_same_name_across_profiles_preserves_signed_inputs(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("unexpected network I/O")

    monkeypatch.setattr(socket, "socket", blocked)
    src = sample(2)
    result = review(src)
    rows = [item for item in result.report["rows"] if item["label"] == "渲染服务"]
    assert len(rows) == 3
    assert {r["protocol"] for r in rows} == {"http", "job", "sse"}
    assert all(r["offline"]["status"] == "blocked" for r in rows)
    assert [r["endpoint"] for r in rows if r["configured"]["status"] == "planned"] == [
        "sse_2"
    ]
    assert result.report["sent"] is False
    assert result.original == src
    normalized = read_json(result.canonical_endpoints)
    assert normalized[2]["model"] == "ModelA/2"
    assert (
        normalized[2]["address"] == "https://node.example.invalid/Pipeline/2/Generate"
    )
    assert normalized[2]["timeout_s"] == 3 and normalized[2]["max_inflight"] == 1
    assert [r["provider"] for r in normalized[3:]] == ["codex", "seedream", "minimax"]
    art = [r for r in result.report["rows"] if r["stage"] == "still"]
    assert [r["display_model"] for r in art] == ["codex", "Seedream-5.0-Pro", "minimax"]
    for key, raw in vars(src).items():
        if raw is None:
            assert key not in result.report["source_sha256"]
        else:
            assert result.report["source_sha256"][key] == sha256(raw).hexdigest()
    for value in [
        "CasePath",
        "100.00",
        "broker.synthetic",
        "Pipeline/2",
        "example.invalid",
    ]:
        assert value not in repr(result)
    other = review(
        Sources(
            src.project,
            src.endpoints,
            src.task.decode().replace("ＧＰＵ", "gpu").encode(),
        )
    )
    assert other.report["task_match"] == result.report["task_match"]
    assert (
        other.report["source_sha256"]["task"] != result.report["source_sha256"]["task"]
    )


def test_diff_uses_bindings_and_never_rebinds():
    src = sample(2)
    original = review(src)
    rows = read_json(original.canonical_endpoints)
    equivalent = review(src, against=encoded(rows[::-1]))
    assert equivalent.report["catalog_comparison"]["equal"]
    rows[1]["address"] = rows[1]["address"].lower()
    rows[1]["auth_ref"] = "broker.other"
    rows[1]["model"] = "modela/2"
    rows[0]["id"] = "new"
    changed = review(src, against=encoded(rows))
    assert changed.report["catalog_comparison"] == {
        "equal": False,
        "missing": ["http_2"],
        "extra": ["new"],
        "changed_fields": {"job_2": ["address", "auth_ref", "model"]},
    }
    assert changed.canonical_endpoints == original.canonical_endpoints
    assert changed.report["rows"] == original.report["rows"]
    assert "broker.other" not in str(changed.report)


def test_migration_preserves_restrictions_and_local_defaults():
    s = sample(1)
    p = review(s)
    assert p.report["profile"] == "desktop"
    assert all(
        row["configured"]["status"] == "blocked"
        for row in p.report["rows"]
        if row["zone"] != "machine"
    )
    s = sample(2)
    p = review(Sources(s.project, s.endpoints, "禁止外发".encode()))
    assert (
        next(row for row in p.report["rows"] if row["endpoint"] == "sse_2")[
            "configured"
        ]["status"]
        == "blocked"
    )
    rows = read_json(s.endpoints)
    del rows[0]["timeout_ms"]
    default = review(Sources(s.project, encoded(rows)))
    assert read_json(default.canonical_endpoints)[0]["timeout_s"] == 60


@pytest.mark.parametrize(
    "task", ["", " ", "\n\r\t", "\u2060\ufeff", "字" * 701, " " * 1400 + "x"]
)
def test_invalid_task_never_returns_fingerprint(task):
    src = sample()
    with pytest.raises(ValueError):
        review(Sources(src.project, src.endpoints, task.encode()))


def test_rejected_catalogues():
    src = sample()
    row = read_json(src.endpoints)[0]
    for bad in [
        encoded([row, row]),
        encoded([{**row, "password": "reject"}]),
        encoded([{**row, "timeout_s": 3}]),
        b'[{"id":"a","id":"b"}]',
        encoded([{**row, "model": "A B"}]),
    ]:
        with pytest.raises(ValueError):
            review(src, against=bad)


def test_read_only_cli(tmp_path, capsys):
    s = sample()
    files = [tmp_path / k for k in ("project", "endpoints", "task", "against")]
    for path, data in zip(files, [s.project, s.endpoints, s.task, b"[]"]):
        path.write_bytes(data)
    cli = [
        str(files[0]),
        "--endpoints",
        str(files[1]),
        "--task",
        str(files[2]),
        "--against",
        str(files[3]),
    ]
    assert main(cli) == 3
    report = json.loads(capsys.readouterr().out)
    assert not report["catalog_comparison"]["equal"]
    files[-1].write_bytes(s.endpoints)
    assert main(cli) == 0
    capsys.readouterr()
    files[2].write_bytes(b"password=mustnotleak")
    with pytest.raises(SystemExit) as cause:
        main(cli)
    assert cause.value.code == 2
    result = capsys.readouterr()
    assert "mustnotleak" not in result.err and not result.out
    assert set(tmp_path.iterdir()) == set(files)


def test_real_import_cannot_broaden_existing_project(tmp_path):
    src = sample(2)
    result = review(src)
    reg = Registry(tmp_path)
    reg.install(read_json(result.canonical_endpoints), revision=0)
    reg.save("current", {"revision": 0, "constraints": ["no_network"]})
    with pytest.raises(ValueError):
        reg.save(
            "current", {"revision": 1, "import": read_json(result.canonical_project)}
        )
    assert reg.view("current")["constraints"] == ["no_network"]


def test_display_aliases_scoped_to_exact_endpoint_and_version():
    src = sample(2)
    alias = {
        "endpoint": "job_2",
        "version": "V2",
        "name": "Model A · 2",
        "aliases": ["  ＭＯＤＥＬＡ／２  "],
    }

    def apply(rows):
        return review(Sources(src.project, src.endpoints, src.task, encoded(rows)))

    original = review(src)
    aliased = apply([alias])
    assert original.canonical_endpoints == aliased.canonical_endpoints
    assert original.report["canonical_sha256"] == aliased.report["canonical_sha256"]
    assert [
        r["endpoint"]
        for r in aliased.report["rows"]
        if r["display_model"] == "Model A · 2"
    ] == ["job_2"]
    assert "aliases" in aliased.report["source_sha256"]
    for invalid in [
        [alias, alias],
        [{**alias, "version": "v2"}],
        [{**alias, "endpoint": "unknown"}],
        [{**alias, "aliases": ["Other"]}],
        [{**alias, "name": "https://test.invalid"}],
    ]:
        with pytest.raises(ValueError):
            apply(invalid)
