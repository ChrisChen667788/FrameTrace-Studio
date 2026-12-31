"""Only anonymous local rehearsal data. None of the checks represents acceptance."""

import base64
import io
import json
import sqlite3
import wave
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from frametrace.advisor.cases_core import digest
from frametrace.bank_review import examples, ledger, run
from frametrace.bank_review.core import code
from frametrace.bank_review.course import encode_pcm, pack
from frametrace.bank_review.roles import checked_chunks


def sample(k):
    return examples()[k]


def b64(b):
    return base64.b64encode(b).decode()


def blob(result, index=0):
    return base64.b64decode(result["artifacts"][index]["base64"])


def adjudicate(d):
    issue = run(41, d)["issues"][0]
    d["decisions"] = {
        "A1": {
            "reviewer": "U",
            "reason": "二次逐框核读",
            "until": d["document"]["until"],
            "engine": "pdf",
            "location": "L1",
            "box": d["lines"][0]["box"],
            "fingerprint": issue["fingerprint"],
        }
    }
    return run(41, d)


def test_41_increment():
    for n in range(20):
        d = sample(41)
        d["lines"][0]["ocr"] = f"示例 {n}"
        assert run(41, d)["anchors"] == []
        r = adjudicate(d)
        assert r["anchors"][0]["frame"] == 35
        assert not r["signed"]


def test_41_negative():
    d = sample(41)
    d["lines"][0]["box"][2] = 0
    with pytest.raises(ValueError):
        run(41, d)
    d = sample(41)
    d["citations"][0]["customer"] = "foreign"
    assert not run(41, d)["anchors"]


def test_41_rollback():
    d = sample(41)
    old = adjudicate(d)
    changed = deepcopy(d)
    changed["lines"][0]["ocr"] = "示例 2001"
    assert not run(41, changed)["anchors"]
    assert not run(41, {**d, "at": d["document"]["until"]})["anchors"]
    assert run(41, d) == old


def test_42_increment():
    d = sample(42)
    assert len(run(42, d)["steps"]) == 1
    auth = SimpleNamespace(
        rule=SimpleNamespace(tenant="T", pid="P", name="U", role="teacher"),
        check=lambda: None,
    )
    download = checked_chunks(auth, d["scope"], [b"ab", b"cd"], roles={"teacher"})
    assert next(download) == b"ab"
    auth.rule.role = "student"
    with pytest.raises(ValueError):
        next(download)


def test_42_negative():
    d = sample(42)
    for mismatch in (
        {"actor": "X"},
        {"project": "Y"},
        {"revoked": True},
        {"online": False},
        {"revision": 3},
    ):
        assert not run(42, {**d, "recheck": {**d["grant"], **mismatch}})["steps"]
    d["rules"].append({**d["rules"][0], "id": "R2", "step": "冲突"})
    with pytest.raises(ValueError):
        run(42, d)


def test_42_rollback():
    d = sample(42)
    d["grant"].update(online=False, offline_until="2024-03-02T00:05:00+08:00")
    d["operation"] = "play"
    assert run(42, d)["state"] == "preview"
    assert run(42, {**d, "at": d["grant"]["offline_until"]})["state"] == "denied"
    assert run(42, {**d, "operation": "download"})["state"] == "denied"
    d["grant"]["online"] = True
    assert run(42, {**d, "operation": "download"})["state"] == "preview"


def test_43_increment():
    d = sample(43)
    for i in range(100):
        t = datetime.fromisoformat(d["at"]) + timedelta(minutes=i)
        d["events"][0]["visible"] = t.isoformat()
        r = run(
            43,
            {
                **d,
                "times": [(t - timedelta(microseconds=1)).isoformat(), t.isoformat()],
                "at": t.isoformat(),
            },
        )
        assert [k["state"] for k in r["frames"]] == ["待确认", "已受理"]


def test_43_negative():
    d = sample(43)
    d["events"][0]["visible"] = "2024-03-01T03:00:00Z"
    with pytest.raises(ValueError):
        run(43, d)


def test_43_rollback():
    d = sample(43)
    final = run(43, d)
    early = run(43, {**d, "times": d["times"][:1], "at": d["times"][0]})
    assert "已受理" not in blob(early).decode()
    assert early["observed"]["timeline"] == []
    assert run(43, d) == final


def test_44_increment():
    d = sample(44)
    # 100 instants across leap-day, pre-/post-cut, makeup Saturday and Sunday.
    for day, before, after in [
        (29, "02-28", "02-29"),
        (1, "02-29", "03-01"),
        (2, "03-01", "03-02"),
        (3, "03-02", "03-02"),
        (4, "03-02", "03-04"),
    ]:
        for delta in range(-10, 10):
            t = datetime(2024, 2 if day == 29 else 3, day, 3) + timedelta(seconds=delta)
            assert run(44, {**d, "at": t.isoformat() + "+08:00"})[
                "business_day"
            ] == "2024-" + (before if delta < 0 else after)


def test_44_negative():
    d = sample(44)
    d["calendar"].update(zone="America/New_York", rollover="02:30")
    with pytest.raises(ValueError):
        run(44, {**d, "at": "2024-03-10T12:00:00Z"})
    d["calendar"]["rollover"] = "01:30"
    with pytest.raises(ValueError):
        run(44, {**d, "at": "2024-11-03T12:00:00Z"})


def test_44_rollback():
    d = sample(44)
    old = run(44, d)
    assert run(44, {**d, "revision": "r2"})["state"] == "pending"
    assert run(44, {**d, "calendar": None})["state"] == "pending"
    assert run(44, d) == old


def test_45_increment():
    d = sample(45)
    for i in range(50):
        d["intents"] = [("consult", "period", "whole")[i % 3]]
        ask = run(45, d)
        assert ask["state"] == "clarify"
        selection = ask["candidates"][i % 2]
        r = run(45, {**d, "cursor": ask["cursor"], "plan": selection})
        assert (
            not r["executed"]
            and r["action"] == ("只读咨询", "核对本期范围", "核对整笔范围")[i % 3]
        )
        assert r["candidates"][0]["id"] == selection


def test_45_negative():
    d = sample(45)
    for update in (
        {"intents": ["period", "whole"]},
        {"customer": "X"},
        {"bill": "OTHER"},
        {"plan": "K1"},
    ):
        assert run(45, {**d, **update})["state"] == "clarify"


def test_45_rollback():
    d = sample(45)
    d.update(cursor=run(45, d)["cursor"], plan="K2")
    assert run(45, {**d, "intents": ["whole"]})["state"] == "clarify"
    assert run(45, d)["action"] == "核对本期范围"


def init(path, scope):
    with closing(sqlite3.connect(path)) as db:
        ledger.initialize(db)
        db.execute(
            "insert into ft8_limit values (?,?,?)", (ledger.account(scope), 500, 2)
        )
        db.commit()


def test_46_increment(tmp_path):
    d = sample(46)
    path = tmp_path / "orders.db"
    init(path, d["scope"])

    def submit(i):
        with closing(sqlite3.connect(path, timeout=20)) as db:
            return ledger.apply(db, d["scope"], d["events"][0], lambda op: True)

    with ThreadPoolExecutor(max_workers=100) as pool:
        results = list(pool.map(submit, range(100)))
    assert len({r["ticket"] for r in results}) == 1
    assert sum(r["created"] for r in results) == 1
    assert sum(r["replay"] for r in results) == 99
    assert all(r["held"] == 120 and r["paid"] == 0 for r in results)


def test_46_negative():
    d = sample(46)
    d["events"].append({**d["events"][0], "amount": 1})
    assert run(46, d)["events"][-1] == {"state": "conflict"}
    d["grant"]["operations"] = ["submit"]
    d["events"] = d["events"][:2]
    assert run(46, d)["events"] == [{"state": "restricted"}] * 2
    with pytest.raises(ValueError):
        run(46, {**d, "cap": 119})


def test_46_rollback(tmp_path):
    d = sample(46)
    path = tmp_path / "orders.db"
    init(path, d["scope"])
    with closing(sqlite3.connect(path)) as db:
        decisions = iter([True, True, False])
        with pytest.raises(ValueError):
            ledger.apply(db, d["scope"], d["events"][0], lambda _: next(decisions))
        assert db.execute("SELECT COUNT(*) FROM ft8_cost").fetchone() == (0,)
    assert run(46, d)["events"][-1]["held"] == 120
    settle = {
        "event": "E4",
        "request": "R1",
        "kind": "settle",
        "document": "DI",
        "proof": code(b"invoice"),
        "amount": 95,
    }
    refund = {
        **settle,
        "event": "E5",
        "kind": "refund",
        "document": "DR",
        "proof": code(b"refund"),
        "amount": 30,
    }
    d["events"].extend([settle, settle, refund, refund])
    assert [r["paid"] for r in run(46, d)["events"][-4:]] == [95, 95, 65, 65]


def test_47_increment():
    d = sample(47)
    first = d["pages"][0]["events"][0]
    latest = {**first, "version": 2, "asset": code(b"new")}
    d["pages"][0]["next"] = "P2"
    d["pages"].append({"cursor": "P2", "next": None, "events": [latest]})
    wire = f"id: E1\r\ndata: {json.dumps(first)}\r\n\r\n"
    r = run(47, {**d, "sse": [wire[:10], wire[10:]]})
    assert r["duplicates"] == 1 and r["candidate"] == latest["asset"]
    assert not r["delivered"]


def test_47_negative():
    d = sample(47)
    first = d["pages"][0]["events"][0]
    accept = {k: v for k, v in first.items() if k != "asset"}
    accept.update(kind="accepted", id="E2")

    def add(e):
        return {**d, "sse": ["data: " + json.dumps(e) + "\n\n"]}

    for bad in (
        {**accept, "session": "Y"},
        {**accept, "turn": 3},
        {**first, "asset": code(b"wrong")},
    ):
        with pytest.raises(ValueError):
            run(47, add(bad))
    with pytest.raises(ValueError):
        run(47, {**add(accept), "live": False})
    d["pages"][0]["events"] = [{**accept, "kind": "idle"}]
    assert not run(47, d)["accepted"]


def test_47_rollback():
    d = sample(47)
    wire = "data: " + json.dumps(d["pages"][0]["events"][0])
    assert not run(47, {**d, "sse": [wire]})["candidate"]
    assert run(47, {**d, "sse": [wire, "\n\n"]})["candidate"] == run(47, d)["candidate"]


def voiced(n):
    d = sample(48)
    d["reveal_frame"] = 2 * n
    d["voices"]["tutor"] = {**d["voices"]["narrator"], "voice": "V2"}
    d["cues"] = []
    for i in range(n):
        speaker = ("narrator", "tutor")[i % 2]
        v = d["voices"][speaker]
        wav = encode_pcm((i + 1).to_bytes(2, "little") * 600)
        binding = [
            "student",
            "Q1",
            "prompt",
            speaker,
            v["voice"],
            v["pronunciation"],
            d["questions"][0]["prompt"],
        ]
        d["cues"].append(
            {
                "id": f"L{i}",
                "question": "Q1",
                "kind": "prompt",
                "speaker": speaker,
                "voice": v["voice"],
                "start": i * 2,
                "end": i * 2 + 1,
                "clip": b64(wav),
                "binding": digest([binding, code(wav)]),
            }
        )
    return d


def test_48_increment():
    r = run(48, voiced(50))
    assert r["pending"] == 0 and len(r["artifacts"]) == 3
    assert "explanations" not in r["paper"]
    for j in (0, 1):
        with wave.open(io.BytesIO(blob(r, 1 + j)), "rb") as w:
            for i in range(50):
                expected = (i + 1 if i % 2 == j else 0).to_bytes(2, "little") * 600
                assert w.readframes(600) == expected
                assert not any(w.readframes(680))


def test_48_negative():
    d = voiced(2)
    d["cues"][0]["clip"] = d["cues"][1]["clip"]
    with pytest.raises(ValueError):
        run(48, d)
    d = sample(48)
    d["role"] = "teacher"
    d["cues"].append(
        {**d["cues"][0], "id": "L2", "start": 99, "end": 125, "kind": "answer"}
    )
    with pytest.raises(ValueError):
        run(48, d)
    d["cues"][1]["start"] = 100
    assert "explanations" in run(48, d)["paper"]
    with pytest.raises(ValueError):
        run(48, {**d, "role": "student"})


def test_48_rollback():
    d = voiced(1)
    old = run(48, d)
    mutable = deepcopy(d)
    mutable["voices"]["narrator"]["approved"] = False
    with pytest.raises(ValueError):
        run(48, mutable)
    assert run(48, sample(48))["state"] == "waiting"
    assert run(48, d) == old


def test_49_increment():
    d = sample(49)
    for e in d["items"]:
        if e["kind"] in ("thumbnail", "qr", "transcript"):
            e["readout"] = ["ＡＮＳ", "\u200bＷＥＲ"]
        if e["kind"] in ("filename", "caption"):
            e["data"] = b64("内 部 密 语".encode())
    r = run(49, d)
    assert [p["index"] for p in r["matches"]] == [1, 2, 4, 5, 6]
    assert "内部" not in str(r) and "ＡＮＳ" not in str(r)


def test_49_negative():
    d = sample(49)
    d["items"][2]["data"] = b64(b'{"nested":{"\\u7b54\\u6848":1}}')
    assert run(49, d)["state"] == "quarantine"
    d["items"][2]["data"] = b64(b"\x00\xff")
    r = run(49, d)
    assert r["unscanned"][0]["index"] == 3 and not r["release"]


def test_49_rollback():
    d = sample(49)
    row = d["items"][1]
    old = row["source_sha"]
    row["source_sha"] = code(b"other")
    assert run(49, d)["state"] == "review"
    row["source_sha"] = old
    assert run(49, d)["state"] == "screened"


def unpack(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {k: z.read(k) for k in z.namelist()}


def test_50_increment():
    d = sample(50)
    d["source"] = voiced(2)
    student = blob(run(50, d))
    assert run(50, {**d, "package": b64(student)})["state"] == "reopened"
    for name in ("scope", "grant", "source"):
        d[name]["role"] = "teacher"
    d["source"] = dict(sample(48), role="teacher")
    teacher = blob(run(50, d))
    assert "explanations.json" in unpack(teacher) and "explanations.json" not in unpack(
        student
    )
    assert run(50, {**d, "package": b64(teacher)})["state"] == "waiting"
    assert run(50, {**sample(50), "package": b64(teacher)})["state"] == "quarantine"


def test_50_negative():
    d = sample(50)
    members = unpack(blob(run(50, d)))
    for field in ("explanations.json", "../rogue", "questions.json", "timeline.json"):
        r = run(50, {**d, "package": b64(pack({**members, field: b"fake"}))})
        assert r["state"] == "quarantine" and not r.get("artifacts")
    del members["script.txt"]
    assert "script.txt" in str(run(50, {**d, "package": b64(pack(members))})["issues"])


def test_50_rollback():
    d = sample(50)
    old = run(50, d)
    d["package"] = b64(blob(old))
    assert (
        run(50, {**d, "recheck": {**d["grant"], "revoked": True}})["state"] == "denied"
    )
    d["grant"].update(online=False, offline_until=d["at"])
    assert run(50, d)["state"] == "denied"
    d["grant"]["online"] = True
    assert run(50, d)["package_sha"] == old["package_sha"]


@pytest.mark.parametrize("n", range(41, 51))
def test_malformed_and_no_signoff(n):
    d = sample(n)
    with pytest.raises(ValueError):
        run(n, {**d, "file": "/not-used"})
    with pytest.raises(ValueError):
        run(n, {})
    r = run(n, d)
    assert not r["independent_acceptance"]
    assert json.loads(json.dumps(r, allow_nan=False)) == r
