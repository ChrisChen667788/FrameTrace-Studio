"""Dedicated integration drill. Run as script to include 100 HTTP races and native workers."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
import json, sqlite3, subprocess, sys, socket, time
import pytest
from frametrace.enterprise8 import team, collab as c, runner, offline, speech
from frametrace.projects import sample, extract
from frametrace.platform_next import isolated
from fastapi.testclient import TestClient


def setup_team(t):
    path = t / "workspace.sqlite"
    film = extract("技术内训", ["镜头一。"])
    film.voice = False
    keys = {}
    with sqlite3.connect(path) as db:
        db.execute(
            "create table revision(pid text,v int,body text,reason text,primary key(pid,v))"
        )
        for name, p in [("cad", sample("flange")), ("film", film)]:
            db.execute(
                "insert into revision values(?,1,?,'seed')", (name, p.model_dump_json())
            )
            for tenant in ("A", "B"):
                for role in ("maker", "owner", "review"):
                    keys[tenant, name, role] = team.provision(
                        db, name, tenant, role, role
                    )
    return runner.Directory(t), keys


def test_speech(tmp_path):
    s, _ = setup_team(tmp_path)

    def act(op, rev=1, **d):
        return speech.action(s, "cad", rev, op, d)

    d = dict(
        focus="flange",
        param="thickness",
        window="W1",
        cursor="X",
        phrase="十五毫米，改为一点八厘米",
    )
    first = act("preview", **d)
    assert first["proposal"]["after"] == 18
    apply = dict(d, digest=first["digest"], nonce=first["nonce"])
    with pytest.raises(ValueError):
        act("apply", **dict(apply, cursor="Z"))
    act("dismiss", window="W1")
    with pytest.raises(ValueError):
        act("apply", **apply)
    for phrase in (
        "一百二毫米",
        "4mm5cm",
        "15",
        "第八孔",
        "15毫米和17毫米",
        "20 inches",
    ):
        with pytest.raises(ValueError):
            act("preview", **dict(d, phrase=phrase))
    second = act(
        "replay", window="W1", cursor="Y", focus="flange", param="thickness", id=1
    )
    applied = dict(
        d,
        cursor="Y",
        phrase=second["phrase"],
        nonce=second["nonce"],
        digest=second["digest"],
    )
    assert act("apply", **applied)["v"] == 2
    with pytest.raises(ValueError):
        act("apply", **applied)
    assert not act("history", rev=2, window="W1")[0]["executable"]
    with s.tx() as db:
        assert c.check_project(db, ("A", "cad", 2)).params["thickness"] == 18


def test_collab(tmp_path):
    s, keys = setup_team(tmp_path)
    key = "A", "cad", 1
    owner, maker, review = [
        keys["A", "cad", role] for role in ["owner", "maker", "review"]
    ]

    def cmd(card, action, **k):
        return c.command(s, key, card, dict(action=action, **k))

    raw = c.decode(cmd(owner, "invite", role="maker", name="user2")["invitation"])
    user = c.accept(s, key, raw)
    with pytest.raises(ValueError):
        c.accept(s, key, raw)
    cmd(user, "edit", base=0, changes={"caption": "A"})
    x = cmd(maker, "edit", base=0, changes={"caption": "B"})
    assert c.state(s, key, review)["branches"][0]["compare"]["caption"] == dict(
        base=None, current="A", incoming="B"
    )
    with pytest.raises(ValueError):
        cmd(owner, "merge", base=1, branch=x["branch"])
    cmd(owner, "merge", base=1, branch=x["branch"], resolve={"caption": "theirs"})
    assert c.state(s, key, maker)["document"] == {"caption": "B"}
    cmd(maker, "queue", job="move")
    job = cmd(user, "claim")
    with s.tx() as db:
        db.execute("update team86_jobs set until=0")

    def renew():
        cmd(user, "renew", job="move", lease=job["lease"], version=job["version"])

    with pytest.raises(ValueError):
        renew()
    recovered = cmd(maker, "claim")
    assert recovered["version"] == job["version"] + 1
    with pytest.raises(ValueError):
        renew()
    cmd(owner, "revoke", name="user2")
    with pytest.raises(ValueError):
        cmd(user, "note", text="bad", frame=1)
    with TestClient(isolated(s)) as t:
        assert t.get("/api/p/cad").status_code == 404
        assert t.get("/api/team/A/cad/1/state").status_code == 401
        assert (
            t.get(
                "/api/team/B/cad/1/state",
                headers={
                    "Authorization": "Bearer " + c.base64.b64encode(maker).decode()
                },
            ).status_code
            == 403
        )


def drill(t):
    store, cards = setup_team(t)
    mod = [sys.executable, "-m", "frametrace.enterprise8.runner"]
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]

    def start():
        s = subprocess.Popen([*mod, "serve", t, "--port", str(port)])
        for _ in range(100):
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    return s
            except OSError:
                time.sleep(0.05)
        s.terminate()
        raise ValueError("service timeout")

    def client(tenant, pid, role):
        return runner.Client(port, (tenant, pid, 1), cards[tenant, pid, role])

    def denied(fn):
        with pytest.raises(HTTPError) as exc:
            fn()
        assert exc.value.code in (403, 409)

    owner, maker, review = [client("A", "cad", r) for r in ("owner", "maker", "review")]
    report = {
        "transport": "127.0.0.1",
        "devices": 1,
        "races": 0,
        "cross_team_denied": 0,
        "privilege_denied": 0,
    }
    s = start()
    try:
        for team_id in ("A", "B"):
            for role in ("owner", "maker", "review"):
                u = client(team_id, "cad", role)
                denied(
                    lambda: (
                        u.cmd("queue", job="bad")
                        if role != "maker"
                        else u.cmd("invite", name="bad", role="maker")
                    )
                )
                report["privilege_denied"] += 1
                u.url = u.url.replace(
                    "/team/" + team_id + "/",
                    "/team/" + ("A" if team_id == "B" else "B") + "/",
                )
                denied(lambda: u.call("/state"))
                report["cross_team_denied"] += 1

        def race(j):
            try:
                return client("A", "cad", "maker").cmd("claim", job=j)
            except HTTPError as e:
                raise AssertionError(e)

        with ThreadPoolExecutor(2) as pool:
            for i in range(100):
                j = f"j{i}"
                maker.cmd("queue", job=j)
                claimed = [r for r in pool.map(race, [j, j]) if r["job"]]
                assert len(claimed) == 1
                r = claimed[0]
                owner.cmd("cancel", job=j, version=r["version"])
                denied(
                    lambda: maker.cmd(
                        "renew", job=j, version=r["version"], lease=r["lease"]
                    )
                )
                report["races"] += 1
        note = dict(frame=12, text="查看孔距", request="note1")
        maker.cmd("note", **note)
        cursor = maker.call("/state")["cursor"]
        s.terminate()
        s.wait(10)
        with pytest.raises(URLError):
            maker.call("/state")
        s = start()
        maker.cmd("note", **note)
        state = review.call("/state?cursor=" + str(cursor))
        assert len(state["notes"]) == 1 and state["events"][0]["seq"] > cursor
        report["restart_replay_notes"] = len(state["notes"])
        procs = {}
        for pid in ("cad", "film"):
            u = client("A", pid, "maker")
            u.cmd("queue", job="final")
            f = t / (pid + ".ftpass")
            f.write_bytes(cards["A", pid, "maker"])
            procs[pid] = subprocess.Popen(
                [*mod, "worker", "A", pid, "1", f, "--port", str(port)],
                stdout=subprocess.PIPE,
            )
        for pid, p in procs.items():
            raw = p.communicate(timeout=160)[0]
            assert p.returncode == 0
            report[pid] = json.loads(raw)
            file = client("A", pid, "maker").call("/jobs/final/media")
            assert c.sha(file) == report[pid]["sha"]
            denied(lambda: client("B", pid, "maker").call("/jobs/final/media"))
        h = report["cad"]["sha"]
        for version, subject in enumerate(
            ["engineering", "appearance", "manufacturing"], start=3
        ):
            user = owner if subject == "manufacturing" else review
            user.cmd(
                "attest",
                job="final",
                version=version,
                scope=subject,
                reference="TEST",
                sha=h,
            )
        owner.cmd("grant", job="final", version=6, recipient="maker", seconds=3, sha=h)
        secret = t / "issuer.key"
        public = t / "verify.pem"
        offline.run("genpkey", "-algorithm", "ED25519", "-out", secret)
        offline.run("pkey", "-in", secret, "-pubout", "-out", public)
        pack = t / "readonly.zip"
        auth = [("A", "cad", 1), cards["A", "cad", "maker"], "final", pack]
        offline.snapshot(store, *auth, secret)
        s.terminate()
        s.wait(10)
        assert (
            offline.read(*auth, public)[1]["sha"] == h
            and not pack.stat().st_mode & 0o222
        )
        with pytest.raises(ValueError):
            offline.read(auth[0], cards["B", "cad", "maker"], "final", pack, public)
        time.sleep(3.1)
        with pytest.raises(ValueError):
            offline.read(*auth, public)
        report["offline"] = (
            "Ed25519 verified when disconnected, wrong recipient and expired blocked"
        )
        return report
    finally:
        if s.poll() is None:
            s.terminate()
            s.wait(10)


if __name__ == "__main__":
    with TemporaryDirectory() as path:
        print(json.dumps(drill(Path(path)), indent=2))
