"""Exercise the real director and advisor entry points with synthetic canaries."""

import base64
import io
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.pipeline_registry import Registry, Stale
from frametrace.pipeline_registry.adapters import ReadOnlyBroker
from frametrace.pipeline_registry.guard import MAX_BODY, encoded, inspect_material
from frametrace.pipeline_registry.transfer import MAX_ENVELOPE, preview
from frametrace.store import Store

CANARY = "synthetic-inspection-marker"
BODY = {"revision": 0, "catalog_revision": 0}


def pack(path, content, comment=b""):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.comment = comment
        archive.writestr(path, content)
    return data.getvalue()


def file(name, data):
    return {"name": name, "base64": base64.b64encode(data).decode()}


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    monkeypatch.setattr(Store, "submit", lambda *_a, **_kw: None)
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        film = client.post(
            "/api/new", data={"kind": "film", "text": "试验镜头。"}
        ).json()
        yield client, film["pid"]


def endpoint():
    return {
        "id": "custom_voice",
        "label": "合成测试",
        "model": "voiceA",
        "version": "r1",
        "steps": ["voice"],
        "protocol": "http",
        "zone": "lan",
        "address": "http://10.0.0.8/Voice",
        "auth_ref": "broker.voice",
    }


def test_no_canary_in_nested_preferences_archives_or_diagnostics(desk, tmp_path):
    client, pid = desk
    path = f"/api/director/{pid}/1"
    inner = pack("note.json", encoded({"config": [{"ＡＰＩ＿ＫＥＹ": CANARY}]}))
    outer = pack("more.zip", inner)
    diagnostic = encoded({"headers": [{"proxy-authorization": CANARY}]})
    log = diagnostic.replace(b"proxy-", b"proxy" + bytes([92]) + b"u002d")
    prefs = {
        "epoch": 0,
        "changes": [
            {
                "op": "alias",
                "id": "plant_drive",
                "word": "试验",
                "prefs": [{"accessToken": CANARY}],
            }
        ],
    }
    for url, payload in (
        (path + "/transfer", dict(BODY, attachments=[file("outer.zip", outer)])),
        (path + "/transfer", dict(BODY, attachments=[file("trace.log", log)])),
        (path + "/transfer", dict(BODY, material={"nested": prefs})),
        (path + "/brief", {"task": "工序介绍", "source": "密码：" + CANARY}),
        (f"/api/advisor/{pid}/1/preferences", prefs),
    ):
        response = client.post(url, json=payload)
        assert response.status_code == 422
        assert CANARY not in response.text
    report = client.get(path + "/diagnostics")
    assert report.status_code == 200
    assert report.headers["content-disposition"].startswith("attachment")
    assert CANARY not in report.text and pid not in report.text
    assert not report.json()["sent"]
    for f in tmp_path.rglob("*.sqlite*"):
        assert CANARY.encode() not in f.read_bytes()


def test_diagnostics_excludes_names_ids_and_user_values(desk, tmp_path):
    client, pid = desk
    path = f"/api/director/{pid}/1"
    reg = Registry(tmp_path)
    reg.install([endpoint()], revision=0)
    reg.save(
        pid,
        {
            "profile": "intranet",
            "revision": 0,
            "selections": {"voice": ["custom_voice"]},
        },
    )
    body = {
        "revision": 1,
        "catalog_revision": 1,
        "material": {"note": CANARY},
        "attachments": [file(CANARY + ".zip", pack(CANARY + ".txt", b"sample"))],
    }
    response = client.post(path + "/transfer", json=body)
    assert response.status_code == 200 and CANARY not in response.text
    result = response.json()
    assert not result["sent"] and result["files"][0]["bytes"] == 6
    assert len(result["steps"]) == 16
    assert next(row for row in result["steps"] if row["id"] == "voice")[
        "transfers"
    ] == [
        {
            "connection": "custom_voice",
            "transport": "lan",
            "zone": "lan",
            "requires_auth": True,
            "approval_required": True,
        }
    ]
    for report in (client.get(path + "/diagnostics").json(), result["diagnostics"]):
        assert set(report) == {
            "schema",
            "material_bytes",
            "file_count",
            "sent",
            "steps",
        }
        assert all(
            word not in str(report)
            for word in [
                CANARY,
                "custom_voice",
                "10.0.0.8",
                "broker.voice",
                "voiceA",
                result["digest"],
            ]
        )
    assert result["diagnostics"]["file_count"] == 1
    changed = client.post(
        path + "/transfer", json=dict(body, instruction="禁止联网")
    ).json()
    voice = next(row for row in changed["steps"] if row["id"] == "voice")
    assert voice["status"] == "blocked" and not voice["transfers"]
    assert changed["digest"] != result["digest"]
    assert client.post(path + "/transfer", json=BODY).status_code == 409
    assert client.post(f"/api/director/{pid}/2/transfer", json=body).status_code >= 400
    assert (
        client.post(
            path + "/transfer", json=dict(body, material={"note": "x" * MAX_ENVELOPE})
        ).status_code
        == 413
    )
    assert (
        client.post(
            path + "/transfer",
            content=b'{"revision":0,"revision":0,"catalog_revision":1}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert reg.view(pid)["revision"] == 1


@pytest.mark.parametrize(
    "extra",
    [
        {"material": {"k": "x" * MAX_BODY}},
        {"material": {"＿_proto＿_": "value"}},
        {"material": {"k": "pass\u200bword=" + CANARY}},
        {"material": {"k": {"a": [{"X_API_KEY": CANARY}]}}},
        {"attachments": [file("trace.log", ("凭据：" + CANARY).encode())]},
        {"attachments": [file("archive.zip", pack("../entry.md", "ok"))]},
        {"attachments": [file("archive.zip", pack("entry.md", "ok", CANARY.encode()))]},
        {"attachments": [file("test.txt", b"normal"), file("TEST.txt", b"duplicate")]},
        {"attachments": [file("bad.zip", b"not a zip")]},
        {"attachments": [file("trace.bin", b"unknown")]},
        {"attachments": [{"name": "trace.txt", "base64": "not-base64"}]},
        {"attachments": [file("note.txt", b"ok")] * 101},
        {"attachments": [file("bad.jsonl", b"{}\nnot-json")]},
        {"endpoint": "unregistered"},
        {"instruction": "Authorization: " + CANARY},
        {"catalog_revision": None},
    ],
)
def test_malformed_input_stops_without_echoing(tmp_path, extra):
    reg = Registry(tmp_path)
    with pytest.raises(ValueError) as error:
        preview(reg, "p", encoded({**BODY, **extra}))
    assert CANARY not in str(error.value)
    assert reg.catalog()["revision"] == 0


def test_read_only_grant_isolation_and_explicit_fallback(tmp_path):
    reg = Registry(tmp_path)
    item = endpoint()
    reg.install([item], revision=0)
    selected = reg.save(
        "p",
        {"profile": "intranet", "revision": 0, "selections": {"voice": [item["id"]]}},
    )
    grant = (
        "p",
        "voice",
        item["id"],
        item["version"],
        item["address"],
        item["auth_ref"],
    )
    opts = {"fingerprint": selected["fingerprint"], "approved": True}
    for i in range(len(grant)):
        changed = list(grant)
        changed[i] = "other"
        with pytest.raises(ValueError):
            reg.mount(
                "p",
                "voice",
                item["id"],
                broker=ReadOnlyBroker({tuple(changed): CANARY}),
                **opts,
            )
    broker = ReadOnlyBroker({grant: CANARY})
    with pytest.raises(ValueError):
        reg.mount(
            "p", "voice", item["id"], broker=broker, **{**opts, "approved": False}
        )
    headers = reg.mount("p", "voice", item["id"], broker=broker, **opts)
    with pytest.raises(TypeError):
        headers["Authorization"] = "other"
    assert reg.retry("p", "voice")["selected"] == [item["id"]]
    local = reg.retry("p", "voice", confirmed_local="speech")
    assert local["transfers"] == [
        {
            "connection": "speech",
            "zone": "machine",
            "transport": "process",
            "requires_auth": False,
            "approval_required": False,
        }
    ]
    assert reg.view("p")["fingerprint"] == selected["fingerprint"]
    reg.save("p", {"revision": 1, "constraints": ["no_voice"]})
    with pytest.raises(Stale):
        reg.mount("p", "voice", item["id"], broker=broker, **opts)
    with pytest.raises(ValueError):
        reg.retry("p", "voice", confirmed_local="speech")
    assert CANARY.encode() not in reg.db.read_bytes()


def test_ordinary_notes_and_nested_data_accepted():
    report = inspect_material(
        {"用户指南": ["如何管理密钥", "token 数量统计"]},
        [
            ("notes.zip", pack("a/b.jsonl", encoded({"pressure": 2.5}) + b"\n{}")),
            ("normal.log", b"[ok] normal\n"),
        ],
    )
    assert len(report["files"]) == 2 and not report["sent"]


@pytest.mark.parametrize(
    "sample",
    [
        # Only an empty PEM heading, never a key or a literal secret in the tree.
        "-" * 5 + "BEGIN RSA PRIVATE KEY" + "-" * 5,
        "Bearer " + CANARY,
        "BASIC " + CANARY,
        "api-key:" + CANARY,
        "sessionToken=" + CANARY,
        "client_secret=" + CANARY,
        "PrivateKey=" + CANARY,
        "Access_Key_Id=" + CANARY,
        "password=" + CANARY,
        "https://example.invalid/?X-Amz-Signature=" + CANARY,
        "https://example.invalid/?sig=" + CANARY,
        "https://tester:" + CANARY + "@example.invalid",
        "Cookie=" + CANARY,
        "AKIA" + CANARY,
        "sk-" + CANARY,
        "github_pat_" + CANARY,
        '{"Password":"' + CANARY + '"}',
        "pass\u200bword:" + CANARY,
        "Ａｐｉ＿Ｋｅｙ：" + CANARY,
    ],
)
def test_normalized_assignment_signatures(sample):
    with pytest.raises(ValueError, match="凭据"):
        inspect_material({"comment": sample})
