"""Local generated files, never production orders or sign-off evidence."""

import hashlib
import json
import shutil

import pytest

from frametrace.delivery_next import trace_files as files


def sample(root, rev=1, project="demo", *, replace=()):
    folder = root / project / f"R{rev}"
    folder.mkdir(parents=True)
    for role in files.PARTS:
        data = f"offline sample {role} {rev if role in replace else 0}"
        (folder / f"{role}.sample").write_text(data)
    return folder


def pin(root, n=1, project="demo"):
    return files.trace(root, project, n, "fingerprint")["binding"]


def add(root, n=1, previous="new", *, replace=()):
    sample(root, n, replace=replace)
    return files.trace(root, "demo", n, "record", head=previous, binding=pin(root, n))


def check(root, head, n=1):
    return files.trace(root, "demo", n, "inspect", head=head, binding=pin(root, n))


def receive(root, head, key, cause, n=1):
    directory = root / "demo" / "events"
    directory.mkdir(exist_ok=True)
    (directory / f"{key}.proof").write_text("synthetic event " + key)
    return files.trace(
        root,
        "demo",
        n,
        "event",
        head=head,
        binding=pin(root, n),
        event=key,
        cause=cause,
    )


def test_100_roundtrips_check_all_seven_files_read_only(tmp_path):
    expected = {}
    head = "new"
    for n in range(1, 101):
        row = add(tmp_path, n, head, replace=("archive", "bill"))
        head = row["head"]
        expected[n] = row["binding"]

    def stamps():
        return {
            p: (p.stat().st_size, p.stat().st_mtime_ns) for p in tmp_path.rglob("*")
        }

    before = stamps()
    for n in range(100, 0, -1):
        report = files.trace(
            tmp_path, "demo", n, "inspect", head=head, binding=expected[n]
        )
        assert report["binding"] == expected[n] and report["head"] == head
        assert report["latest"] == 100 and report["revision"] == n
        assert report["state"] == ("review" if n == 100 else "blocked")
        assert report["originals_checked"]
        for role in files.PARTS:
            data = (tmp_path / "demo" / f"R{n}" / f"{role}.sample").read_bytes()
            assert report["origin"][role] == hashlib.sha256(data).hexdigest()
        assert not any(
            report[x]
            for x in (
                "issuable",
                "published",
                "recorded",
                "dispatched",
                "independent_acceptance",
            )
        )
    assert before == stamps()


@pytest.mark.parametrize("role", files.PARTS)
def test_stale_fingerprint_and_file_replacement(tmp_path, role):
    folder = sample(tmp_path)
    original = pin(tmp_path)
    path = folder / f"{role}.sample"
    before = path.read_bytes()
    path.write_bytes(before[::-1])
    with pytest.raises(ValueError):
        files.trace(tmp_path, "demo", 1, "record", head="new", binding=original)
    assert not (tmp_path / "demo" / "receipts").exists()
    path.write_bytes(before)
    first = files.trace(tmp_path, "demo", 1, "record", head="new", binding=original)
    path.write_bytes(before[::-1])
    with pytest.raises(ValueError):
        files.trace(
            tmp_path, "demo", 1, "inspect", head=first["head"], binding=original
        )
    path.write_bytes(before)
    path.rename(folder / f"{role}.renamed")
    with pytest.raises(ValueError):
        check(tmp_path, first["head"])


@pytest.mark.parametrize(
    "cause,role,scope",
    [
        ("refund", "bill", {"cost", "package"}),
        ("expired", "permit", {"rights", "package"}),
        ("withdraw", "material", {"script", "master", "visuals", "package", "rights"}),
        (
            "rollback",
            "build",
            {"script", "master", "visuals", "package", "rights", "cost"},
        ),
    ],
)
def test_late_event_only_affects_revisions_sharing_that_source(
    tmp_path, cause, role, scope
):
    a = add(tmp_path)
    b = add(tmp_path, 2, a["head"], replace=("archive",))
    c = add(tmp_path, 3, b["head"], replace=("archive", role))
    row = receive(tmp_path, c["head"], "Late", cause)
    assert row["recorded"] and not row["originals_checked"]
    assert row["event_affected_revisions"] == [1, 2]
    assert set(check(tmp_path, row["head"], 2)["recheck"]) == scope
    assert not check(tmp_path, row["head"], 3)["recheck"]
    with pytest.raises(ValueError):
        receive(tmp_path, row["head"], "Late", cause)
    (tmp_path / "demo" / "events" / "Late.proof").write_text("swapped")
    with pytest.raises(ValueError):
        check(tmp_path, row["head"], 3)


def test_project_revision_and_receipt_rollback_are_rejected(tmp_path):
    a = add(tmp_path)
    b = add(tmp_path, 2, a["head"], replace=("bill",))
    with pytest.raises(ValueError):
        check(tmp_path, a["head"])
    with pytest.raises(ValueError):
        files.trace(
            tmp_path, "demo", 2, "inspect", head=b["head"], binding=a["binding"]
        )
    shutil.copytree(tmp_path / "demo", tmp_path / "foreign")
    with pytest.raises(ValueError):
        files.trace(
            tmp_path, "foreign", 1, "inspect", head=b["head"], binding=a["binding"]
        )
    with pytest.raises(ValueError):
        files.trace(
            tmp_path,
            "demo",
            1,
            "event",
            head=b["head"],
            binding=pin(tmp_path, 1, "foreign"),
            event="x",
            cause="refund",
        )
    current = tmp_path / "demo" / "receipts" / "000002.json"
    original = current.read_bytes()
    current.write_bytes(original.replace(b'"revision":2', b'"revision":3'))
    with pytest.raises(ValueError):
        check(tmp_path, b["head"])
    current.unlink()
    with pytest.raises(ValueError):
        check(tmp_path, b["head"])


def test_no_link_empty_file_ambiguity_or_overwrite(tmp_path):
    folder = sample(tmp_path)
    slot = folder / "bill.sample"
    slot.unlink()
    for mode in ("link", "hardlink", "empty"):
        if mode == "link":
            slot.symlink_to(folder / "archive.sample")
        elif mode == "hardlink":
            slot.hardlink_to(folder / "archive.sample")
        else:
            slot.touch()
        with pytest.raises(ValueError):
            pin(tmp_path)
        slot.unlink()
    slot.write_bytes(b"x")
    other = folder / "bill.csv"
    other.write_bytes(b"x")
    with pytest.raises(ValueError):
        pin(tmp_path)
    other.unlink()
    ident = pin(tmp_path)
    saved = files.trace(tmp_path, "demo", 1, "record", head="new", binding=ident)
    with pytest.raises(ValueError):
        files.trace(tmp_path, "demo", 1, "record", head=saved["head"], binding=ident)
    with pytest.raises(FileExistsError):
        files._append(
            folder.parent, folder.parent / "receipts", {"replacement": True}, 1
        )
    assert check(tmp_path, saved["head"])["binding"] == ident


def test_cli_proof_replay_is_not_an_approval(tmp_path, capsys):
    root = sample(tmp_path).parent
    args = ["--root", str(tmp_path), "--project", "demo", "--revision", "1"]
    assert files.main(["fingerprint", *args]) == 0
    out = capsys.readouterr().out
    assert "offline sample" not in out and str(tmp_path) not in out
    args += ["--binding", json.loads(out)["binding"]]
    assert files.main(["record", *args, "--head", "new"]) == 0
    head = json.loads(capsys.readouterr().out)["head"]
    (root / "events").mkdir()
    (root / "events" / "late.proof").write_bytes(b"sample refund")
    assert (
        files.main(
            ["event", *args, "--head", head, "--event", "late", "--cause", "refund"]
        )
        == 3
    )
    event = json.loads(capsys.readouterr().out)
    assert event["recorded"] and not event["issuable"]
    assert files.main(["inspect", *args, "--head", event["head"]]) == 3
    assert json.loads(capsys.readouterr().out)["recheck"] == ["cost", "package"]
    assert files.main(["inspect", *args, "--head", head]) == 2
    output = capsys.readouterr()
    assert not output.out and str(tmp_path) not in output.err
