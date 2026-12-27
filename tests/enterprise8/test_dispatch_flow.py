"""Loopback ASGI → three synthetic HTTP adapters → real project ledger.

No API secrets, provider SDKs, external services, or remote billing are used.
"""

import http.client
import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.enterprise8 import meter
from frametrace.enterprise8.runner import Directory
from frametrace.pipeline_registry import Registry
from frametrace.store import Store
from tests.art_review.test_bridge import gateways as gateways  # noqa: PLC0414 - re-export fixture
from tests.art_review.test_scene import scene


@dataclass
class Desk:
    client: TestClient
    store: Directory
    pid: str
    gateways: dict

    @property
    def prefix(self):
        return f"/api/director/{self.pid}/1"

    def studio(self, op, data):
        return self.client.post(f"/api/studio/{self.pid}/1/run/{op}", json=data)

    def plan(self, brief=None):
        if brief is None:
            brief = {
                k: v for k, v in scene().items() if k not in {"protected", "reference"}
            }
        quote = (
            self.client.post(self.prefix + "/plan", json=brief)
            .raise_for_status()
            .json()
        )
        assert quote["ready"]
        return {
            **brief,
            "fingerprint": quote["fingerprint"],
            "planId": quote["planId"],
            "maxCents": quote["maxCents"],
            "approved": True,
            "allowSharing": True,
        }

    def send(self, data):
        return self.client.post(self.prefix + "/dispatch", json=data)

    def set_prices(self, **prices):
        for provider, price in prices.items():
            self.gateways["config"][provider]["maxCents"] = price
        self.gateways["file"].write_text(json.dumps(self.gateways["config"]))

    def status(self, reservation):
        return meter.art_status(self.store, self.pid, 1, reservation)

    def accounts(self):
        with self.store.tx() as db:
            return meter.summary(db, self.pid)


@pytest.fixture
def desk(tmp_path, monkeypatch, gateways):
    allowed = {("127.0.0.1", c["port"]) for c in gateways["config"].values()}
    orig = http.client.HTTPConnection.connect
    denied = []

    def loopback(conn):
        if (conn.host, conn.port) not in allowed:
            denied.append("denied")
            raise AssertionError("test permits fixture sockets only")
        return orig(conn)

    monkeypatch.setattr(http.client.HTTPConnection, "connect", loopback)
    monkeypatch.setattr(Store, "submit", lambda *_a, **_kw: None)
    monkeypatch.delenv("FT_ADVISOR_EMBED", raising=False)
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        pid = (
            client.post("/api/new", data={"kind": "film", "text": "合成测试。"})
            .raise_for_status()
            .json()["pid"]
        )
        registry = Registry(tmp_path)
        registry.install([], revision=0, art_external=True)
        d = Desk(client, Directory(tmp_path), pid, gateways)
        settings = client.put(
            d.prefix + "/settings", json={"revision": 0, "profile": "hybrid"}
        )
        assert settings.raise_for_status().json()["art_dispatch"]["allowed"]
        yield d
    assert not denied


def test_reject_unapproved_repriced_changed_and_nonlocal_before_hold(desk):
    args = desk.plan()
    assert args["maxCents"] == 6
    for changed in (
        {"approved": 1},
        {"allowSharing": "true"},
        {"allowSharing": False},
        {"maxCents": 6.0},
        {"maxCents": 5},
        {"fingerprint": "0" * 64},
        {"planId": "1" * 64},
        {"camera": "俯拍"},
        {"approved": False},
    ):
        assert desk.send({**args, **changed}).status_code in {409, 422}
    response = desk.client.post(
        desk.prefix + "/dispatch", json=args, headers={"sec-fetch-site": "cross-site"}
    )
    assert response.status_code == 403
    desk.set_prices(codex=2, seedream=1)  # same total, different per-provider caps
    assert desk.send(args).status_code == 422
    updated = desk.plan()
    assert updated["maxCents"] == 6 and updated["planId"] != args["planId"]
    desk.client.put(
        desk.prefix + "/settings", json={"revision": 1, "constraints": ["no_network"]}
    ).raise_for_status()
    assert desk.send(updated).status_code in {409, 422}
    assert desk.send(desk.plan()).status_code in {409, 422}
    assert not desk.gateways["calls"]
    assert meter.art_limits(desk.store, desk.pid) is None


def test_reference_permission_rechecked_at_send(desk):
    data = desk.plan(scene())
    assert desk.send(data).status_code == 422
    digest = desk.client.post(desk.prefix + "/plan", json=scene()).json()[
        "referenceSha256"
    ]
    for action in ("仅内部", "允许展示", "撤回"):
        desk.studio(
            "v102",
            {
                "hash": digest,
                "action": action,
                "proof": "synthetic",
                "until": "2099-01-01",
            },
        ).raise_for_status()
        if action == "仅内部":
            assert desk.send(data).status_code == 422
        elif action == "允许展示":
            data = desk.plan(scene())
    assert desk.send(data).status_code in {403, 422}
    assert not desk.gateways["calls"]
    assert meter.art_limits(desk.store, desk.pid) is None


def test_same_approved_request_four_clients_one_charge_intent(desk):
    data = desk.plan()
    gate = Barrier(4, timeout=10)

    def request(_):
        gate.wait()
        return desk.send(data).raise_for_status().json()

    with ThreadPoolExecutor(4) as pool:
        receipts = list(pool.map(request, range(4)))
    assert len({r["batch"] for r in receipts}) == 1
    (first,) = (r for r in receipts if not r.get("reused"))
    assert first["status"] == "review" and first["reservedCents"] == 6
    rows = desk.status(first["reservation"])
    calls = desk.gateways["calls"]
    assert len(calls) == 3 and {r["provider"] for r in calls} == set(rows)
    for request in calls:
        provider = request["provider"]
        item = rows[provider]
        assert request["key"] == item["bid"]
        assert request["contract"] == item["scene"] == first["contract"]
        assert request["maxCents"] == item["held"]
        assert item["remote"] == "order-" + provider and item["receipt"] is None
        assert item["state"] == "确认受理" and item["dispatch"] == "art_accepted"
    summary = desk.accounts()
    assert (summary["total"], summary["held"], summary["paid"]) == (3, 6, 0)
    assert not summary["billing_complete"]
    assert desk.send(data).json()["reused"] and len(calls) == 3
    assert desk.accounts() == summary


@pytest.mark.parametrize("fault", ["disconnect", "timeout", "mismatch", "no_receipt"])
def test_unknown_receipt_frozen_even_after_replay(desk, fault):
    desk.gateways["fault"]["seedream"] = fault
    data = desk.plan()
    result = desk.send(data).raise_for_status().json()
    assert result["status"] == "blocked"
    rows = desk.status(result["reservation"])
    unknown = rows["seedream"]
    assert unknown["dispatch"] == "art_unknown" and unknown["remote"] is None
    assert unknown["state"] == "受理未知" and unknown["held"] == 2
    assert desk.accounts()["unknown_acceptance"] == 1
    assert desk.studio(
        "n083",
        {
            "action": "确认未扣款",
            "order": unknown["bid"],
            "amount": 0,
            "receipt": "fake-release",
            "cap": 6,
            "slots": 3,
        },
    ).status_code in {409, 422}
    assert desk.send(data).json()["reused"]
    assert desk.status(result["reservation"]) == rows
    assert len(desk.gateways["calls"]) == 3


def test_free_then_reprice_same_scene_does_not_freeze_money(desk):
    desk.set_prices(codex=0, seedream=0, minimax=0)
    result = desk.send(desk.plan()).raise_for_status().json()
    assert result["status"] == "review" and "reservation" not in result
    assert meter.art_limits(desk.store, desk.pid) is None
    desk.set_prices(codex=3, seedream=2, minimax=1)
    replay = desk.send(desk.plan()).raise_for_status().json()
    assert replay["batch"] == result["batch"] and replay["reused"]
    assert "reservation" not in replay and "reservedCents" not in replay
    assert len(desk.gateways["calls"]) == 3
    assert meter.art_limits(desk.store, desk.pid) is None


@pytest.mark.parametrize(("cap", "slots"), [(6, 4), (50, 3)])
def test_existing_project_ceiling_blocks_entire_group_then_retry(desk, cap, slots):
    hold = {
        "action": "预占",
        "order": "existing",
        "amount": 1,
        "cap": cap,
        "slots": slots,
    }
    desk.studio("n083", hold).raise_for_status()
    data = desk.plan()
    assert desk.send(data).status_code == 422
    assert not desk.gateways["calls"]
    assert desk.client.get(desk.prefix + "/latest").json()["last"] is None
    assert desk.accounts()["total"] == 1 and desk.accounts()["held"] == 1
    desk.studio(
        "n083",
        {**hold, "action": "确认未扣款", "amount": 0, "receipt": "existing-release"},
    ).raise_for_status()
    assert desk.send(data).raise_for_status().json()["status"] == "review"
    assert meter.art_limits(desk.store, desk.pid) == (cap, slots)
    assert desk.accounts()["total"] == 4 and desk.accounts()["held"] == 6
    assert len(desk.gateways["calls"]) == 3


def test_mixed_free_timeout_occupies_slot_until_reviewed_zero_statement(desk):
    limit = {"action": "预占", "order": "bootstrap", "cap": 20, "slots": 3, "amount": 1}
    desk.studio("n083", limit).raise_for_status()
    desk.studio(
        "n083", {**limit, "action": "确认未扣款", "amount": 0, "receipt": "boot-zero"}
    ).raise_for_status()
    desk.set_prices(codex=0)
    desk.gateways["fault"]["codex"] = "disconnect"
    result = desk.send(desk.plan()).raise_for_status().json()
    assert result["status"] == "blocked" and result["reservedCents"] == 5
    rows = desk.status(result["reservation"])
    assert rows["codex"]["state"] == "受理未知"
    assert desk.accounts()["unresolved_charges"] == 3
    more = {**limit, "order": "extra"}
    assert desk.studio("n083", more).status_code == 422
    statement = {
        "action": "登记或复核",
        "operator": "a",
        "order": rows["codex"]["bid"],
        "proof": "synthetic",
        "receipt": "codex-zero",
        "amount": 0,
    }
    assert desk.studio("x501", {**statement, "amount": 1}).status_code == 422
    desk.studio("x501", statement).raise_for_status()
    assert desk.studio("x501", statement).status_code == 422
    assert desk.studio("n083", more).status_code == 422
    desk.studio("x501", {**statement, "operator": "b"}).raise_for_status()
    reconciled = desk.status(result["reservation"])["codex"]
    assert reconciled["state"] == "确认未扣款"
    assert reconciled["paid"] == reconciled["held"] == 0
    assert desk.accounts()["unresolved_charges"] == 2
    desk.studio("n083", more).raise_for_status()


def test_historical_reconciliation_requires_explicit_original_version(desk):
    from tests.art_review.test_scene import grades

    data = desk.plan()
    result = desk.send(data).raise_for_status().json()
    rows = desk.status(result["reservation"])
    batch = result["batch"]
    desk.client.post(
        desk.prefix + "/select", json={"batch": batch, "ratings": grades()}
    ).raise_for_status()
    current = (
        desk.client.post(desk.prefix + "/apply", json={"batch": batch, "shot": "S01"})
        .raise_for_status()
        .json()
    )
    assert current["v"] == 2 and desk.send(data).status_code == 409
    url = f"/api/studio/{desk.pid}/2/run/x501"
    statement = {
        "action": "登记或复核",
        "operator": "a",
        "order": rows["codex"]["bid"],
        "proof": "synthetic",
        "receipt": "codex-paid",
        "amount": 1,
    }
    for patch in (
        {},
        {"order_rev": 0},
        {"order_rev": 2},
        {"order_rev": 3},
        {"order_rev": True},
    ):
        assert desk.client.post(url, json={**statement, **patch}).status_code == 422
    assert desk.accounts()["held"] == 6
    original = {**statement, "order_rev": 1}
    desk.client.post(url, json=original).raise_for_status()
    assert desk.client.post(url, json=original).status_code == 422
    reviewed = {**original, "operator": "b"}
    assert desk.client.post(url, json={**reviewed, "amount": 0}).status_code == 422
    for _ in range(2):
        desk.client.post(url, json=reviewed).raise_for_status()
    assert desk.accounts()["held"] == 5 and desk.accounts()["paid"] == 1
    assert all(r["rev"] == 1 for r in desk.accounts()["rows"])
    assert desk.status(result["reservation"])["codex"]["receipt"] == "codex-paid"
    assert desk.client.get(f"/api/p/{desk.pid}").json()["data"] == current["data"]
    assert len(desk.gateways["calls"]) == 3


def test_two_approved_scenes_compete_for_one_available_group(desk):
    gate = Barrier(2, timeout=10)
    base = {k: v for k, v in scene().items() if k not in {"protected", "reference"}}
    plans = [desk.plan({**base, "task": task}) for task in ("S01", "S02")]

    def request(data):
        gate.wait()
        return desk.send(data)

    with ThreadPoolExecutor(2) as pool:
        receipts = list(pool.map(request, plans))
    assert sorted(r.status_code for r in receipts) == [200, 422]
    (first,) = (r.json() for r in receipts if r.is_success)
    assert first["status"] == "review"
    calls = desk.gateways["calls"]
    assert len(calls) == 3 and {c["contract"] for c in calls} == {first["contract"]}
    assert desk.accounts()["total"] == 3
    assert desk.accounts()["held"] == 6
    assert desk.accounts()["paid"] == 0


@pytest.mark.parametrize("phase", ["before_hold", "before_send"])
@pytest.mark.parametrize("change", ["new_revision", "no_network", "revoke"])
@pytest.mark.parametrize("free", [True, False])
def test_approval_conditions_change_during_dispatch(
    desk, monkeypatch, phase, change, free
):
    """Pause at the commit boundaries and change *real* authorization state."""
    from frametrace import art_review as art

    if free:
        desk.set_prices(codex=0, seedream=0, minimax=0)
    digest = desk.client.post(desk.prefix + "/plan", json=scene()).json()[
        "referenceSha256"
    ]
    desk.studio(
        "v102",
        {
            "hash": digest,
            "action": "允许展示",
            "until": "2099-01-01",
            "proof": "synthetic",
        },
    ).raise_for_status()
    data = desk.plan(scene())
    did_change = []

    def revoke():
        did_change.append(change)
        if change == "no_network":
            Registry(desk.store.root).save(
                desk.pid, {"revision": 1, "constraints": ["no_network"]}
            )
        elif change == "new_revision":
            _, project = Store.read(desk.store, desk.pid, 1)
            project.title = "另一个窗口已保存"
            with desk.store.tx() as db:
                assert desk.store.save_tx(db, desk.pid, 1, project, "fixture") == 2
        else:
            with desk.store.tx() as db:
                db.execute(
                    "insert into rights_log (sha,scope,pid) values(?,?,?)",
                    (digest, "撤回", desk.pid),
                )

    dispatch = art.dispatch

    def interrupt(root, payload, *, on_new, **kwargs):
        def at_forced_boundary():
            if phase == "before_hold":
                revoke()
            hooks = on_new()
            if phase == "before_send":
                revoke()
            return hooks

        return dispatch(root, payload, on_new=at_forced_boundary, **kwargs)

    monkeypatch.setattr(art, "dispatch", interrupt)
    response = desk.send(data)
    assert did_change == [change]
    if phase == "before_send" and change == "no_network" and response.is_success:
        assert response.json()["status"] == "blocked"
    else:
        assert response.status_code in {403, 409, 422}
    assert not desk.gateways["calls"]
    if phase == "before_hold" or free:
        assert meter.art_limits(desk.store, desk.pid) is None
    else:
        summary = desk.accounts()
        assert (
            summary["total"] == 3
            and summary["paid"] == 0
            and summary["unknown_acceptance"] == 0
        )
        assert summary["unsent"] == 3 and summary["held"] == 0
        assert summary["pending"] == 0 and summary["billing_complete"]
        if response.is_success:
            assert response.json()["releasedCents"] == 6
            assert response.json()["reservedCents"] == 0
