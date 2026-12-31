"""Synthetic file comparisons in disposable folders only. No approvals are issued."""

import hashlib
import json
import os
import socket

import pytest

from frametrace.delivery_next import gate
from frametrace.delivery_next import gate_files as files


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def save(path, data):
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
    path.write_bytes(raw)
    return sha(raw)


@pytest.fixture
def bundle(tmp_path, monkeypatch):
    def offline(*a, **kw):
        pytest.fail("network access")

    monkeypatch.setattr(socket, "socket", offline)
    build = tmp_path / "build"
    build.mkdir()
    (build / "index.html").write_text("synthetic local content")
    src = tmp_path / "submission"
    proofs = src / "proofs"
    proofs.mkdir(parents=True)
    base = files.audit(build, "isolated")
    scope = {k: base[k] for k in ("project", "build", "catalog")}
    local = {**scope, "records": [], "incidents": []}
    detached = {**scope, "schema": files.FORMAT, "records": [], "incidents": []}
    reference = tmp_path / "detached.json"

    def evidence(group="tickets", item="T001", device=None):
        data = f"temporary bytes {group} {item}".encode()
        row = {"group": group, "item": item, "proof": sha(data)}
        if device is not None:
            row["device"] = device
        local["records"].append({**row, "build": base["build"], "status": "reported"})
        detached["records"].append(row)
        path = proofs / (row["proof"] + ".proof")
        path.write_bytes(data)
        return path

    def invoke(**overrides):
        save(src / "inventory.json", local)
        opts = {
            "source": src,
            "reference": reference,
            "expected": save(reference, detached),
        }
        return files.audit(build, "isolated", **(opts | overrides))

    return build, src, reference, local, detached, evidence, invoke


def slot(result, group="tickets", item="T001"):
    return next(r for r in result["slots"] if r["group"] == group and r["item"] == item)


def test_empty_cli_lists_every_slot_and_changes_nothing(bundle, capsys):
    build, *_ = bundle
    before = list(build.parent.iterdir())
    assert files.main(["--project", "isolated", "--build-root", str(build)]) == 3
    report = json.loads(capsys.readouterr().out)
    assert report["state"] == "blocked" and not report["reference_pinned"]
    assert len(report["slots"]) == 960 == report["total"]
    assert all("未提交此项" in r["reasons"] for r in report["slots"])
    assert report["verified_total"] == 0 and not report["independent_acceptance"]
    assert list(build.parent.iterdir()) == before


def test_no_detached_table_never_turns_digest_into_approval(bundle):
    *_, add, invoke = bundle
    item = add()
    result = invoke(reference=None, expected=None)
    assert slot(result)["observed_sha256"] == sha(item.read_bytes())
    assert result["verified_total"] == 0
    assert result["coverage"]["tickets"]["reported"] == 1
    assert any("外部指纹" in x for x in slot(result)["reasons"])


def test_matching_all_controlled_files_means_only_human_review(bundle):
    *_, add, invoke = bundle
    for group, keys in gate.requirements()[0].items():
        for key in keys:
            add(group, key, key if group == "devices" else None)
    result = invoke()
    assert result["state"] == "review" and result["verified_total"] == 960
    assert not any(r["reasons"] for r in result["slots"])
    assert not any(
        result[k]
        for k in ("dispatched", "release", "published", "independent_acceptance")
    )
    assert "人工" in result["next_step"]


@pytest.mark.parametrize(
    "change", ["missing", "empty", "swap", "symlink", "hardlink", "folder"]
)
def test_one_bad_original_does_not_hide_unrelated_gaps(bundle, change):
    build, src, _, _, _, add, invoke = bundle
    p = add()
    add("tools", gate.requirements()[0]["tools"][0])
    if change == "missing":
        p.unlink()
    if change == "empty":
        p.write_bytes(b"")
    if change == "swap":
        p.write_bytes(
            b"same length replacement".ljust(p.stat().st_size, b"x")[: p.stat().st_size]
        )
    if change == "symlink":
        p.rename(build.parent / "real")
        p.symlink_to(build.parent / "real")
    if change == "hardlink":
        os.link(p, build.parent / "linked")
    if change == "folder":
        p.rename(build.parent / "real")
        p.mkdir()
    report = invoke()
    assert report["verified_total"] == 1
    assert slot(report)["reasons"]
    assert len(report["slots"]) == 960 and not report["release"]
    assert str(src) not in json.dumps(report)
    if change == "swap":
        assert slot(report)["observed_sha256"] == sha(p.read_bytes())


@pytest.mark.parametrize(
    "change", ["catalog", "project", "build", "group", "item", "proof", "device"]
)
def test_external_identity_binding(bundle, change):
    _, _, _, _, detached, add, invoke = bundle
    row = detached["records"]
    if change == "device":
        add("devices", "first", "desk-1")
        row[0]["device"] = "desk-2"
    else:
        add()
        if change in ("catalog", "build", "project"):
            detached[change] = "different" if change == "project" else "a" * 64
            with pytest.raises(ValueError):
                invoke()
            return
        if change == "group":
            row[0]["group"] = "actions"
            row[0]["item"] = gate.requirements()[0]["actions"][0]
        elif change == "item":
            row[0]["item"] = "T002"
        else:
            row[0]["proof"] = "b" * 64
    assert invoke()["verified_total"] == 0


@pytest.mark.parametrize(
    "change", ["failed", "withdrawn", "pending", "stale", "build", "catalog"]
)
def test_no_credit_for_unresolved_or_stale_claims(bundle, change):
    _, _, _, local, _, add, invoke = bundle
    add()
    if change == "stale":
        local["records"][0]["build"] = "d" * 64
    elif change in ("build", "catalog"):
        local[change] = "d" * 64
    else:
        local["records"][0]["status"] = change
    report = invoke()
    assert not report["verified_total"] and slot(report)["reasons"]


@pytest.mark.parametrize(
    "change",
    [
        "wrong_pin",
        "missing_pin",
        "same_folder",
        "verified",
        "pass",
        "extra",
        "trusted_status",
        "duplicate",
        "event_duplicate",
        "device_repeat",
    ],
)
def test_untrusted_status_and_ambiguous_evidence_are_invalid(bundle, change):
    _, src, reference, local, detached, add, invoke = bundle
    add()
    opts = {}
    if change == "wrong_pin":
        opts["expected"] = "f" * 64
    if change == "missing_pin":
        opts["expected"] = None
    if change == "same_folder":
        opts["reference"] = src / "independent.json"
        save(opts["reference"], detached)
    if change in ("verified", "pass"):
        local["records"][0]["status"] = change
    if change == "extra":
        local["verified"] = True
    if change == "trusted_status":
        detached["records"][0]["verified"] = True
    if change == "duplicate":
        detached["records"] *= 2
    if change == "event_duplicate":
        local["incidents"].append(
            {"kind": "billing", "proof": local["records"][0]["proof"]}
        )
    if change == "device_repeat":
        add("devices", "first", "Desk")
        add("devices", "second", "desk")
    with pytest.raises(ValueError):
        invoke(**opts)
    assert reference.is_file()


@pytest.mark.parametrize(
    "mode", ["reported", "omitted", "extra", "wrong_kind", "mismatch", "missing"]
)
def test_unresolved_incidents_always_freeze_and_missing_events_remain_visible(
    bundle, mode
):
    _, src, _, local, detached, _, invoke = bundle
    data = b"synthetic incident"
    event = {"kind": "billing", "proof": sha(data)}
    if mode != "omitted":
        local["incidents"] = [event.copy()]
    if mode != "extra":
        detached["incidents"] = [event.copy()]
    if mode == "wrong_kind":
        local["incidents"][0]["kind"] = "critical"
    if mode != "missing":
        (src / "proofs" / (sha(data) + ".proof")).write_bytes(
            data if mode != "mismatch" else b"altered"
        )
    report = invoke()
    assert report["unresolved"] == (2 if mode == "wrong_kind" else 1)
    assert report["state"] == "blocked" and not report["published"]
    notes = report["incidents"][0]["reasons"]
    assert "未结事件仍阻断发行" in notes
    if mode == "omitted":
        assert "提交清单漏报事件" in notes
    if mode == "extra":
        assert "独立对照表未匹配此事件" in notes
    if mode == "mismatch":
        assert "本地原件摘要不符" in notes
    if mode == "missing":
        assert "缺少本地原件" in notes


def test_rename_or_replace_build_file_invalidates_exact_reference(bundle):
    build, _, _, _, _, add, invoke = bundle
    add()
    initial = invoke()
    with pytest.raises(ValueError):
        (build / "index.html").rename(build / "other.html")
        invoke()
    (build / "other.html").rename(build / "index.html")
    (build / "index.html").write_bytes(b"modified")
    assert files.audit(build, "isolated")["build"] != initial["build"]
    with pytest.raises(ValueError):
        invoke()


def test_modified_during_scan_fails_before_reporting(bundle, monkeypatch):
    *_, add, invoke = bundle
    p = add()
    original = files._Snapshot.recheck

    def swap(snapshot):
        p.write_bytes(b"late edit")
        original(snapshot)

    monkeypatch.setattr(files._Snapshot, "recheck", swap)
    with pytest.raises(ValueError, match="变化"):
        invoke()


def test_invalid_inventory_does_not_echo_payload(bundle, capsys):
    build, src, *_ = bundle
    (src / "inventory.json").write_text('{"project":"DO_NOT_ECHO","project":"demo"}')
    assert (
        files.main(
            ["--build-root", str(build), "--project", "isolated", "--source", str(src)]
        )
        == 2
    )
    log = capsys.readouterr()
    assert not log.out and "DO_NOT_ECHO" not in log.err


def test_folder_build_includes_empty_source_and_checks_saved_pins(bundle):
    build, src, reference, _, _, add, invoke = bundle
    proof = add()
    result = invoke()
    report = slot(result)
    assert (
        report["observed_sha256"]
        == report["reported_sha256"]
        == report["reference_sha256"]
        == sha(proof.read_bytes())
    )
    assert result["comparison_sha256"] == sha(reference.read_bytes())
    assert result["inventory_sha256"] == sha((src / "inventory.json").read_bytes())
    (build / "__init__.py").touch()
    changed = files.audit(build, "isolated")
    assert changed["build_files"] == 2 and changed["build"] != result["build"]


def test_build_or_proof_directory_link_not_followed(bundle):
    build, src, _, _, _, add, invoke = bundle
    add()
    actual = (src / "proofs").rename(src.parent / "data")
    (src / "proofs").symlink_to(actual, target_is_directory=True)
    assert invoke()["verified_total"] == 0
    (build / "linked").symlink_to(actual, target_is_directory=True)
    with pytest.raises(ValueError):
        files.audit(build, "isolated")
