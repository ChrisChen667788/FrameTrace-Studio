import time, pytest
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from frametrace import receipts as r, readiness as gate, panel, paired86
from frametrace.studio_ops import n083, x502, x506, x601
from frametrace.production import defaults, fingerprint
from frametrace.enterprise8 import meter


@pytest.fixture
def signers(monkeypatch, tmp_path, dbctx):
    people = {
        "entry": "operator",
        "audit": "audit",
        "check": "finance",
        "editor": "edit",
        "j1": "judge",
        "j2": "judge",
        "device": "fleet",
        "customer": "power",
    }
    keys = {k: Ed25519PrivateKey.generate() for k in people}
    records = []
    now = int(time.time())
    for k, role in people.items():
        records.append(
            dict(
                id=k,
                person=k,
                org="Org-" + k,
                public=keys[k].public_key().public_bytes_raw().hex(),
                enabled=True,
                role=role,
                until=now + 100 * 86400,
                **{"from": now - 50},
            )
        )
    path = tmp_path / "roster.json"
    path.write_bytes(
        r.encode(
            dict(
                project=dbctx.pid,
                keys=records,
                organizations={
                    role: [v["org"] for v in records if v["role"] == role]
                    for role in people.values()
                },
            )
        )
    )
    path.chmod(0o600)
    monkeypatch.setenv("FT_TRUST_FILE", str(path))
    return keys, path


def order():
    return dict(
        provider="tripo-studio",
        account="acct",
        remote="s1",
        job="job1",
        sha256="e" * 64,
    )


def invoice(row=None, refund=0, units=35, tx="one"):
    x = row or order()
    prefix = ",".join(x506.key(x))
    unit = x506.UNITS[x["provider"]]
    content = ",".join(x506.HEADER) + "\n" + f"{prefix},{tx},charge,{units},{unit},\n"
    if refund:
        content += f"{prefix},refund1,refund,{refund},{unit},{tx}\n"
    return dict(
        mode="仅试算",
        source=b"Original invoice: " + content.encode(),
        orders=r.encode([x]),
        statement=content.encode(),
    )


def approve(c, keys, d):
    x506.run(c, d)
    req = r.strict((c.out / "request.json").read_bytes())
    entry, check = [r.encode(r.sign(req, k, keys[k], 1)) for k in ("entry", "check")]
    return dict(d, mode="双签入账", author=entry, review=check)


def test_signed_credit_and_reversal(dbctx, signers):
    keys, registry = signers
    c = dbctx
    d = approve(c, keys, invoice())
    for change in [
        dict(author=d["review"]),
        dict(source=b"not the same receipt"),
        dict(statement=invoice(units=20)["statement"]),
    ]:
        with pytest.raises(ValueError):
            x506.run(c, dict(d, **change))
    assert x506.run(c, d)["rows"][0]["净额"] == 35
    assert "新增 0" in x506.run(c, d)["summary"]
    first = (c.out / "balances.json").read_bytes()
    assert gate.make(c, "finance", "a" * 64, "通过", first, d["source"])
    assert x506.run(c, approve(c, keys, invoice(refund=19)))["rows"][0]["净额"] == 16
    with pytest.raises(ValueError):
        x506.run(c, d)
    with pytest.raises(ValueError):
        x506.run(
            c, approve(c, keys, invoice(row=dict(order(), remote="s2", job="other")))
        )
    with c.store.tx() as db:
        assert db.execute("select count(*) from supplier_lines").fetchone()[0] == 2
        assert db.execute("select count(*) from supplier_audit").fetchone()[0] == 2


def test_ark_linked_debit(dbctx, signers):
    keys, _ = signers
    c = dbctx
    n083.run(c, dict(defaults(n083.SPEC), order="local", amount=100))
    job = dict(order="local", prompt="本机测试", title="核销", authorization="Test")
    job["approval"] = x502.run(c, dict(job, materials=[]))["data"]["approval"]
    meter.submit(
        c.store, c.pid, 1, job, lambda *a: dict(id="sid", data=[{"id": "received"}])
    )
    row = dict(
        order(),
        job="local",
        provider="ark",
        remote="sid",
        sha256=fingerprint(meter.payload(job)),
    )
    for d in [
        invoice(row, units=101),
        invoice(dict(row, remote="wrong")),
        invoice(dict(row, sha256="1" * 64)),
    ]:
        with pytest.raises(ValueError):
            x506.run(c, approve(c, keys, d))
    with c.store.tx() as db:
        assert meter.status(db, c.pid, "local")["held"] == 100
    for refund in (0, 12, 35):
        d = invoice(row, refund=refund)
        if refund == 35:
            d["statement"] = (
                d["statement"].split(b"refund1")[0]
                + b"refund1,refund,12,CNY-fen,one\nark,acct,sid,refund2,refund,23,CNY-fen,one\n"
            )
        x506.run(c, approve(c, keys, d))
        with c.store.tx() as db:
            assert meter.summary(db, c.pid)["paid"] == 35 - refund
            assert meter.status(db, c.pid, "local")["held"] == 0


@pytest.mark.parametrize(
    "bad",
    [
        "refund",
        "fraction",
        "negative",
        "unknown",
        "duplicate",
        "ref",
        "unit",
        "column",
        "waiver",
    ],
)
def test_bad_supplier_lines(bad):
    d = invoice(refund=36 if bad == "refund" else 3)
    text = d["statement"].decode()
    edit = {
        "fraction": (",35,", ",35.0,"),
        "negative": (",35,", ",-35,"),
        "unknown": (",acct,", ",other,"),
        "ref": (",one\n", ",two\n"),
        "unit": ("credit", "CNY-fen"),
        "column": ("remote", "other"),
        "waiver": ("charge", "waiver"),
    }
    if bad in edit:
        text = text.replace(*edit[bad])
    if bad == "duplicate":
        text += text.splitlines()[1] + "\n"
    with pytest.raises(ValueError):
        x506.read(d["orders"], text.encode())


def test_receipt_integrity_and_revoke(dbctx, signers, monkeypatch):
    keys, path = signers
    c = dbctx
    build = "a" * 64
    args = dict(
        action="签发请求",
        gate="剪辑接管",
        decision="通过",
        build=build,
        first=b"manifest-v1",
        second=b"rebuilt",
    )
    x601.run(c, args)
    req = r.strict((c.out / "request.json").read_bytes())
    t = int(time.time())
    monkeypatch.setattr(r.time, "time", lambda: t)
    env = r.sign(req, "editor", keys["editor"], 1)
    d = dict(args, action="登记回执", signature=r.encode(env))
    assert x601.run(c, d)["data"]["count"] == 1
    assert "已有" in x601.run(c, d)["summary"]
    for change in [
        dict(build="f" * 64),
        dict(decision="退回"),
        dict(second=b"swapped"),
        dict(signature=r.encode(dict(env, signature="AAAA"))),
    ]:
        with pytest.raises(ValueError):
            x601.run(c, dict(d, **change))
    assert not any(i["通过"] for i in gate.report(c, "f" * 64))
    monkeypatch.setattr(r.time, "time", lambda: t + 86400)
    assert not any(i["通过"] for i in gate.report(c, build))
    monkeypatch.setattr(r.time, "time", lambda: t + 1)
    roster = r.strict(path.read_bytes())
    original = path.read_bytes()
    next(x for x in roster["keys"] if x["id"] == "editor")["enabled"] = False
    path.write_bytes(r.encode(roster))
    assert not any(i["通过"] for i in gate.report(c, build))
    path.write_bytes(original)
    decline = dict(args, decision="退回")
    x601.run(c, decline)
    reject = r.sign(
        r.strict((c.out / "request.json").read_bytes()), "editor", keys["editor"], 1
    )
    assert (
        x601.run(c, dict(decline, action="登记回执", signature=r.encode(reject)))[
            "data"
        ]["count"]
        == 0
    )
    with pytest.raises(ValueError):
        x601.run(c, d)


@pytest.mark.parametrize(
    "kind,doc",
    [
        (
            "fleet",
            dict(
                items=[
                    dict(loopback=1, verified=True, certificate=str(n))
                    for n in range(2)
                ]
            ),
        ),
        (
            "lab",
            dict(
                sample=True, within=True, trace=dict(certificate_sha256=r.sha(b"test"))
            ),
        ),
        ("pilot", dict(passed=False)),
        ("release", dict(items=[])),
    ],
)
def test_no_demo_evidence(dbctx, kind, doc):
    with pytest.raises(ValueError):
        gate.make(dbctx, kind, "e" * 64, "通过", r.encode(doc), b"test")


def test_no_self_approval(dbctx, signers):
    keys, path = signers
    raw = r.strict(path.read_bytes())
    next(x for x in raw["keys"] if x["id"] == "check")["person"] = "entry"
    path.write_bytes(r.encode(raw))
    with pytest.raises(ValueError):
        x506.run(dbctx, approve(dbctx, keys, invoice()))


def test_signed_scores_recheck_and_replay(dbctx, signers, tmp_path):
    keys, _ = signers
    c = dbctx
    build = "2" * 64
    frozen = tmp_path / "plan"
    paired86.enroll(Path(__file__).parents[2] / "docs/paired86.json", frozen)
    plan = r.strict(frozen.read_bytes())
    host = dict(plan=plan, package="3" * 64, private={})
    answers = {}
    for k, item in plan["plan"]["tests"].items():
        pair = {}
        for side in ("local", "volcano"):
            pair[side] = dict(
                ok=True,
                paid=0,
                attempts=1,
                minutes=3,
                receipt=fingerprint(["receipt", k, side]),
                sha=fingerprint([k, side]),
                cap=item["cap"],
                input=fingerprint(item),
            )
        host["private"][k] = dict(
            id=k,
            hashes=[fingerprint([k, i]) for i in range(2)],
            source=["local", "volcano"],
            records=pair,
            eligible=True,
        )
        answers[k] = dict(prompt=item["prompt"], A=80, B=75, reason="本机验算")
    votes = []
    for k in ("j1", "j2"):
        sheet = dict(judge=k, digest=plan["digest"], answers=answers)
        payload = panel.ballot(c, build, fingerprint(host), host["package"], sheet)
        votes.append(dict(sheet=sheet, signature=r.sign(payload, k, keys[k], 1)))
    blob = r.encode(dict(host=host, votes=votes))
    assert [x["median"] for x in panel.tally(c, build, blob)["cases"]] == [5] * 3
    with pytest.raises(ValueError):
        panel.tally(c, "4" * 64, blob)
    with pytest.raises(ValueError):
        panel.tally(c, build, r.encode(dict(host=host, votes=[votes[0]] * 2)))
    votes[0]["sheet"]["answers"]["Bank"]["B"] = 1
    with pytest.raises(ValueError):
        panel.tally(c, build, r.encode(dict(host=host, votes=votes)))


def test_refund_and_revocation_invalidate_existing_signoff(dbctx, signers):
    keys, path = signers
    d = approve(dbctx, keys, invoice())
    x506.run(dbctx, d)
    first = (dbctx.out / "balances.json").read_bytes()
    build = "1" * 64
    payload = gate.make(dbctx, "finance", build, "通过", first, d["source"])
    with pytest.raises(ValueError):
        gate.record(dbctx, payload, r.sign(payload, "check", keys["check"], 1))
    gate.record(dbctx, payload, r.sign(payload, "audit", keys["audit"], 1))

    def verified():
        return any(row["通过"] for row in gate.report(dbctx, build))

    assert verified()
    saved = path.read_bytes()
    roster = r.strict(saved)
    roster["keys"][0]["enabled"] = False
    path.write_bytes(r.encode(roster))
    assert not verified()
    path.write_bytes(saved)
    assert verified()
    x506.run(dbctx, approve(dbctx, keys, invoice(refund=35)))
    assert not verified()
    with pytest.raises(ValueError):
        gate.make(dbctx, "finance", build, "通过", first, d["source"])


def test_signed_blind_ballots_are_still_required(dbctx, signers):
    keys, path = signers
    envs = [r.sign(dict(score=25), k, keys[k], 1) for k in ("j1", "j2")]
    evidence = dict(proof={"judges": envs})
    assert gate.verify_inner(dbctx, "blind", evidence, "independent") == {"j1", "j2"}
    with pytest.raises(ValueError):
        gate.verify_inner(dbctx, "blind", evidence, "j1")
    roster = r.strict(path.read_bytes())
    next(x for x in roster["keys"] if x["id"] == "j1")["enabled"] = False
    path.write_bytes(r.encode(roster))
    with pytest.raises(ValueError):
        gate.verify_inner(dbctx, "blind", evidence, "independent")


def test_request_per_project_signer_and_role(dbctx, signers):
    keys, path = signers
    roster = r.strict(path.read_bytes())
    roster["organizations"]["power"] = ["wrong-org"]
    path.write_bytes(r.encode(roster))
    with pytest.raises(ValueError):
        r.registry(dbctx)


def test_latest_proof_changes_even_when_totals_are_identical(dbctx, signers):
    keys, _ = signers
    build = "b" * 64
    report = dict(passed=True, build=build, source="first")
    dbctx.latest = lambda op: dict(data=report)
    request = gate.make(dbctx, "power", build, "通过", b"deliverable", b"independent")
    gate.record(dbctx, request, r.sign(request, "customer", keys["customer"], 1))
    assert sum(row["通过"] for row in gate.report(dbctx, build)) == 1
    report["source"] = "new"
    assert sum(row["通过"] for row in gate.report(dbctx, build)) == 0


def test_readiness_endpoint_is_revision_scoped(dbctx):
    from fastapi.testclient import TestClient
    from frametrace.app import create_app

    with TestClient(
        create_app(dbctx.store.root), headers={"x-frametrace": "local"}
    ) as client:
        url = f"/api/studio/{dbctx.pid}/1/acceptance"
        data = client.get(url).raise_for_status().json()
        assert not data["public"] and not data["regression"] and not data["build"]
        assert len(data["rows"]) == 12 and not any(x["通过"] for x in data["rows"])
