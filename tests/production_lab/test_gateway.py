"""Run the real catalogue through the local API, and exercise reopening, race and rights boundaries."""

import json
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.production_lab import core
from frametrace.production_lab.__main__ import main, package, verify


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = tmp_path_factory.mktemp("lab-blank")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FT_DEMO_BUILDS", "manual")
        with TestClient(create_app(path), headers={"x-frametrace": "local"}) as api:
            api.path = path
            api.items = api.get("/api/projects").raise_for_status().json()
            api.rev = api.get("/api/lab/catalog").raise_for_status().json()["revision"]
            yield api


def route(client, slot=0):
    item = client.items[slot]
    return f"/api/lab/{item['pid']}/{item['v']}"


def sample(n):
    return {
        "step": n,
        "inputs": core.feature(n).example,
        "client_id": uuid4().hex,
        "catalog": core.revision(),
        "parent": None,
    }


def test_catalog_and_public_boundary(client):
    resp = client.get("/api/lab/catalog")
    assert resp.status_code == 200 and resp.headers["cache-control"] == "no-store"
    rows = resp.json()["items"]
    assert [r["step"] for r in rows] == list(range(101, 251))
    assert [rows[n]["target"] for n in [0, 49, 50, 99, 100, -1]] == [
        "12.0.0",
        "12.49.0",
        "13.0.0",
        "13.49.0",
        "14.0.0",
        "14.49.0",
    ]
    assert len({r["group"] for r in rows}) == 15
    assert (
        client.post(
            route(client) + "/run", headers={"x-frametrace": "other"}, json=sample(101)
        ).status_code
        == 403
    )
    assert (
        client.get(
            "/api/lab/catalog", headers={"sec-fetch-site": "cross-site"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize("n", range(101, 251))
def test_real_http_roundtrip(client, n):
    base = route(client)
    req = sample(n)
    result = client.post(base + "/run", json=req)
    assert result.status_code == 200, result.text[:140]
    item = result.json()
    report = item["result"]
    assert report["step"] == n and item["origin"] == "example"
    assert item["inputs"] == req["inputs"]
    assert not report["published"] and not report["independent_acceptance"]
    assert (
        core.sha(core.encode({k: v for k, v in report.items() if k != "result_sha256"}))
        == report["result_sha256"]
    )
    url = base + "/runs/" + item["job"]
    assert client.get(url).json() == item
    for f in report["files"]:
        answer = client.get(url + "/file/" + f["name"])
        assert answer.status_code == 200 and len(answer.content) == f["size"]
        assert core.sha(answer.content) == f["sha256"]
    replay = client.post(base + "/run", json=req)
    assert replay.json() == item
    assert (
        client.get(base + "/history", params={"step": n}).json()["items"][0]["job"]
        == item["job"]
    )
    req["inputs"].pop(next(iter(req["inputs"])))
    assert client.post(base + "/run", json=req).status_code == 422


def test_refuse_cross_scope_or_conflicting_replay(client):
    base = route(client)
    req = sample(151)
    item = client.post(base + "/run", json=req).json()
    path = "/runs/" + item["job"]
    assert client.get(route(client, 1) + path).status_code == 404
    assert (
        client.get(
            base
            + path
            + "/file/"
            + item["result"]["files"][0]["name"]
            + "?audience=external"
        ).status_code
        == 403
    )
    assert client.get(base + path + "/file/not-found.json").status_code == 404
    assert (
        client.post(
            base + "/run", json={**sample(101), "client_id": req["client_id"]}
        ).status_code
        == 409
    )
    assert (
        client.post(
            base + "/run", json={**sample(151), "catalog": "outdated"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            base + "/run", json={**sample(101), "parent": item["job"]}
        ).status_code
        == 409
    )
    assert (
        client.post(
            route(client, 1) + "/run", json={**sample(151), "parent": item["job"]}
        ).status_code
        == 404
    )
    next_item = client.post(
        base + "/run", json={**sample(151), "parent": item["job"]}
    ).json()
    assert next_item["parent"] == item["job"] and next_item["job"] != item["job"]
    assert client.get(base + path).json() == item


def test_rights_rechecked_at_file_read_and_duplicate(client):
    base = route(client, 1)
    req = sample(171)
    item = client.post(base + "/run", json=req).json()
    f = item["result"]["files"][0]
    url = base + "/runs/" + item["job"] + "/file/" + f["name"]
    with sqlite3.connect(client.path / "workspace.sqlite") as db:
        db.execute(
            "insert into rights_log(sha,scope) values(?,?)", (f["sha256"], "撤回")
        )
    assert client.get(url).status_code == 409
    assert (
        client.get(base + "/runs/" + item["job"] + "?audience=external").status_code
        == 403
    )
    assert client.get(base + "/history?step=171&audience=external").status_code == 403
    assert client.post(base + "/run", json=req).status_code == 409
    with sqlite3.connect(client.path / "workspace.sqlite") as db:
        db.execute(
            "insert into rights_log(sha,scope,until) values(?,?,?)",
            (f["sha256"], "仅内部", "2099-01-01"),
        )
        db.execute(
            "update lab_files set body=zeroblob(length(body)) where job=?",
            (item["job"],),
        )
    assert client.get(url).status_code == 409


def test_reject_bad_json_duplicate_keys_infinite_values(client):
    url = route(client) + "/run"
    assert client.post(url, content=b'{"a":1,"a":2}').status_code == 422
    assert client.post(url, content=b" " * (core.INPUT_LIMIT + 2049)).status_code == 413
    field = next(
        f
        for f in core.registry().values()
        if any(type(v) is int for v in f.example.values())
    )
    k = next(k for k, v in field.example.items() if type(v) is int)
    for bad in [False, 2**55, "123", None, [], {}]:
        body = sample(field.step)
        body["inputs"][k] = bad
        assert client.post(url, json=body).status_code == 422
    raw = json.dumps(sample(field.step)).replace(
        '"' + k + '": ' + str(field.example[k]), '"' + k + '": 1e999', 1
    )
    assert client.post(url, content=raw).status_code == 422


def test_race_during_compute_cannot_commit_to_older_revision(client, monkeypatch):
    from frametrace import production_lab as lab

    original = lab.execute
    pid = client.items[2]["pid"]

    def race(f, inputs):
        ans = original(f, inputs)
        with sqlite3.connect(client.path / "workspace.sqlite") as db:
            db.execute(
                "insert into revision (pid,v,body,reason) select pid,v+1,body,'edit' from revision where pid=? and v=1",
                (pid,),
            )
        return ans

    monkeypatch.setattr(lab, "execute", race)
    assert client.post(route(client, 2) + "/run", json=sample(101)).status_code == 409
    with sqlite3.connect(client.path / "workspace.sqlite") as db:
        assert (
            db.execute("select count(*) from lab_runs where pid=?", (pid,)).fetchone()[
                0
            ]
            == 0
        )


def test_history_pagination_no_repeated_or_missing_record(client):
    base = route(client, 1)
    ids = [
        client.post(base + "/run", json=sample(101)).json()["job"] for _ in range(22)
    ]
    first = client.get(base + "/history?step=101").json()
    last = client.get(base + "/history?step=101&before=" + str(first["next"])).json()
    assert [r["job"] for r in first["items"] + last["items"]][:22] == ids[::-1]
    assert last["next"] is None


@pytest.mark.parametrize(
    "name",
    [
        "../../out.csv",
        "/absolute.json",
        "evil.command",
        "out.py",
        "a..json",
        "manifest.JSON",
        "result.json",
        "name\n.csv",
    ],
)
def test_untrusted_output_name(name):
    with pytest.raises(ValueError):
        core.checked_files({name: b"x"})


def test_cli_exact_files_no_overwrite_and_tamper(tmp_path, capsys):
    folder = tmp_path / "run"
    assert main(["sample", "111"]) == 0
    raw = capsys.readouterr().out
    path = tmp_path / "inputs.json"
    path.write_text(raw)
    args = ["run", "111", "--input", str(path), "--out", str(folder)]
    assert main(args) == 0
    pin = json.loads(capsys.readouterr().out)["manifest_sha256"]
    assert main(args) == 2
    assert main(["verify", str(folder), "--pin", pin]) == 0
    assert verify(folder, pin)["files_verified"] == 6
    extra = folder / "extra.txt"
    extra.write_bytes(b"hold")
    with pytest.raises(ValueError):
        verify(folder, pin)
    extra.unlink()
    original = (folder / "part.step").read_bytes()
    (folder / "part.step").write_bytes(b"z" + original[1:])
    with pytest.raises(ValueError):
        verify(folder, pin)
    with pytest.raises(ValueError):
        verify(folder, "0" * 64)


def test_package_survives_move_but_symlink_rejected(tmp_path):
    item = core.feature(151)
    pin = package(item, item.example, tmp_path / "one")["manifest_sha256"]
    folder = (tmp_path / "one").rename(tmp_path / "two")
    assert verify(folder, pin)["catalog_matches"]
    source = (folder / "input.json").rename(tmp_path / "input.json")
    (folder / "input.json").symlink_to(source)
    with pytest.raises(ValueError):
        verify(folder, pin)
