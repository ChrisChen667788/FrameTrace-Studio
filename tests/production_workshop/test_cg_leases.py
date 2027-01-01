"""Private coordinator. Payloads are transfer fixtures, never accepted video frames."""

import json
import subprocess
import sys
from hashlib import sha256

import pytest

from frametrace import cg_leases as lease
from frametrace.cg_render import digest
from tools import cg_leases as cli


def fixture_plan(ranges):
    recipe = {
        "schema": 1,
        "preset": "check",
        "width": 960,
        "spp": 4,
        "fps": 24,
        "ranges": ranges,
        **{k: digest(k) for k in ("map", "driver", "blend", "physics")},
    }
    return recipe | {"job": digest(recipe)}


@pytest.fixture
def queue(tmp_path):
    q = tmp_path / "trial"
    lease.initialize(q, fixture_plan([[7, 9]]))
    return q


@pytest.mark.parametrize(
    "ranges",
    [
        [],
        [[1, 2], [2, 3]],
        [[1, 2], [4, 5]],
        [[240, 241]],
        [[True, 1]],
        [[1440, 1441]],
        [[1, 25]],
    ],
)
def test_plan_rejected_before_write(tmp_path, ranges):
    with pytest.raises(ValueError):
        lease.initialize(tmp_path / "bad", fixture_plan(ranges))
    assert not (tmp_path / "bad").exists()


def test_plan_pin_and_non_overwrite(queue):
    with pytest.raises(ValueError):
        lease.initialize(queue, fixture_plan([[1, 3]]) | {"job": "a" * 64})
    with pytest.raises(FileExistsError):
        lease.initialize(queue, fixture_plan([[7, 9]]))


def test_expiry_heartbeat_and_backwards_clock(queue, monkeypatch):
    clock = [100]
    monkeypatch.setattr(lease.time, "time_ns", lambda: clock[0] * 10**9)
    ticket = lease.claim(queue, "w", 2)
    token = ticket["token"]
    with pytest.raises(ValueError):
        lease.renew(queue, "other", token, 10)
    clock[0] = 101
    assert lease.renew(queue, "w", token, 5)["until_ns"] == 106 * 10**9
    assert lease.renew(queue, "w", token, 1)["until_ns"] == 106 * 10**9
    clock[0] = 105
    assert lease.claim(queue, "other", 5) is None
    clock[0] = 104
    with pytest.raises(ValueError, match="backwards"):
        lease.status(queue)
    clock[0] = 106
    with pytest.raises(ValueError, match="Expired"):
        lease.renew(queue, "w", token, 5)
    again = lease.claim(queue, "w", 6)
    assert again["attempt"] == 2 and again["token"] != token
    payload = b"old transfer"
    (queue / ticket["upload"]).write_bytes(payload)
    with pytest.raises(ValueError, match="Expired"):
        lease.receive(queue, "w", token, sha256(payload).hexdigest())
    lease.release(queue, "w", again["token"])
    assert lease.status(queue)["available"] == 1


def test_retransmission_and_post_transfer_damage(queue):
    t = lease.claim(queue, "host", 120)
    target = queue / t["upload"]
    content = b"private CPU bytes"
    target.write_bytes(content)
    args = queue, "host", t["token"]
    expected = sha256(content).hexdigest()
    with pytest.raises(ValueError, match="digest"):
        lease.receive(*args, "a" * 64)
    assert not lease.receive(*args, expected)["repeated"]
    assert lease.receive(*args, expected)["repeated"]
    with pytest.raises(ValueError):
        lease.release(*args)
    assert lease.status(queue, verify=True)["rechecked"] == 1
    target.write_bytes(b"changed")
    with pytest.raises(ValueError, match="Conflicting"):
        lease.receive(*args, sha256(b"changed").hexdigest())
    with pytest.raises(ValueError, match="digest"):
        lease.status(queue, verify=True)


def test_expiry_during_transfer(queue, monkeypatch):
    clock = [200]
    monkeypatch.setattr(lease.time, "time_ns", lambda: clock[0] * 10**9)
    t = lease.claim(queue, "worker", 1)
    (queue / t["upload"]).write_bytes(b"delayed")
    original = lease._artifact

    def deferred(*args):
        result = original(*args)
        clock[0] += 1
        return result

    monkeypatch.setattr(lease, "_artifact", deferred)
    with pytest.raises(ValueError, match="Expired"):
        lease.receive(queue, "worker", t["token"], sha256(b"delayed").hexdigest())
    assert lease.status(queue)["received"] == 0


def test_symlink_handoff_rejected(queue, tmp_path):
    ticket = lease.claim(queue, "a", 20)
    target = tmp_path / "other"
    target.write_bytes(b"test")
    (queue / ticket["upload"]).symlink_to(target)
    with pytest.raises(ValueError):
        lease.receive(queue, "a", ticket["token"], sha256(b"test").hexdigest())


def test_competing_processes(tmp_path):
    q = tmp_path / "trial"
    lease.initialize(q, fixture_plan([[1, 3], [4, 6], [7, 9]]))
    block = """from pathlib import Path
import json,sys
from frametrace.cg_leases import claim
print(json.dumps(claim(Path(sys.argv[1]), sys.argv[2], 300)))
"""
    ps = [
        subprocess.Popen(
            [sys.executable, "-B", "-c", block, str(q), f"c{i}"],
            stdout=subprocess.PIPE,
            text=True,
        )
        for i in range(5)
    ]
    rows = [json.loads(p.communicate(timeout=30)[0]) for p in ps]
    assert all(p.returncode == 0 for p in ps)
    assert sorted(r["first"] for r in rows if r) == [1, 4, 7]
    assert rows.count(None) == 2 and lease.status(q)["active"] == 3


def test_cli_scopes_and_status(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "storage_root", lambda: tmp_path)
    q = tmp_path / "projects" / "trial"
    q.parent.mkdir()
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps(fixture_plan([[1, 3]])))
    with pytest.raises(SystemExit):
        cli.main(["init", str(tmp_path / "render"), "--plan", str(plan)])
    cli.main(["init", str(q), "--plan", str(plan)])
    cli.main(["claim", str(q), "--worker", "a"])
    cli.main(["status", str(q)])
    shown = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert (
        shown["active"] == 1 and "token" not in shown and shown["signed_off"] is False
    )


def test_variable_shots_pts_tail_and_reopen(tmp_path):
    import sqlite3

    from frametrace.cg_timeline import cuts, fingerprint

    shots, mapping = cuts(
        [
            {"start": 1, "title": "倾倒", "camera": "A", "layer": "main"},
            {"start": 6, "title": "吊装", "source": 91, "rate": "-1"},
        ],
        9,
    )
    tl = {
        "schema": "ft-timeline/1",
        "sources": mapping,
        "shots": shots,
        "media": "b" * 64,
        "edges": [0, 2, 4, 7, 9, 12, 14, 16, 18, 20],
        "unit": [1, 48],
        "uncertain": [],
    }
    tl["timeline"] = fingerprint(tl)
    plan = lease.timeline_plan(tl, 3)
    assert plan["ranges"] == [[1, 3], [4, 5], [6, 8], [9, 9]]
    with pytest.raises(ValueError):
        lease.timeline_plan(dict(tl, uncertain=[3]), 3)
    with pytest.raises(ValueError):
        lease.initialize(tmp_path / "bad", dict(plan, ranges=[[1, 9]]))
    folder = tmp_path / "lease"
    lease.initialize(folder, plan)
    first = lease.claim(folder, "a", 30)
    assert (
        first["edges"] == [0, 2, 4, 7]
        and first["camera"] == "A"
        and first["layer"] == "main"
    )
    assert lease.claim(folder, "b", 30)["sources"] == [4, 5]
    assert lease.claim(folder, "c", 30)["sources"] == [91, 90, 89]
    lease.release(folder, "a", first["token"])
    assert lease.claim(folder, "d", 30)["attempt"] == 2
    with sqlite3.connect(folder / lease.DATABASE) as db:
        db.execute("DELETE FROM parts WHERE first=9")
    with pytest.raises(ValueError, match="boundaries"):
        lease.status(folder)


def test_legacy_requires_original_pin_and_idle_queue(tmp_path):
    import sqlite3

    folder = tmp_path / "legacy"
    legacy = fixture_plan([[1, 2], [3, 4]])
    lease.initialize(folder, legacy)
    live = lease.claim(folder, "a", 60)
    with sqlite3.connect(folder / lease.DATABASE) as db:
        db.execute("DROP TABLE spec")
    with pytest.raises(ValueError, match="Legacy"):
        lease.claim(folder, "b", 60)
    with pytest.raises(ValueError, match="pending"):
        lease.bind_legacy(folder, legacy)
    with sqlite3.connect(folder / lease.DATABASE) as db:
        db.execute(
            "UPDATE parts SET worker=NULL, token=NULL, until_ns=NULL WHERE token=?",
            (live["token"],),
        )
    with pytest.raises(ValueError, match="mismatch"):
        lease.bind_legacy(folder, fixture_plan([[1, 2]]))
    assert lease.bind_legacy(folder, legacy)["bound"] == 2
    assert lease.claim(folder, "c", 30)["first"] == 1
    with pytest.raises(ValueError, match="already"):
        lease.bind_legacy(folder, legacy)
