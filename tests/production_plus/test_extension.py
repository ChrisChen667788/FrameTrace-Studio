"""A local API run must be recoverable and revocable. These are not signed orders."""

import base64
import io
import json
import sqlite3
from contextlib import closing
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.production_lab import core
from frametrace.production_plus import feature, registry, revision
from frametrace.production_plus.__main__ import main
from frametrace.production_plus.flow import FORMAT, run_flow, verify_flow
from frametrace.production_plus.packages import verify
from frametrace.production_plus.recipes import RECIPES, example, make


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    path = tmp_path_factory.mktemp("extension")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FT_DEMO_BUILDS", "manual")
        with TestClient(create_app(path), headers={"x-frametrace": "local"}) as api:
            api.root = path
            api.projects = api.get("/api/projects").raise_for_status().json()
            yield api


def route(api, n=0):
    row = api.projects[n]
    return f"/api/plus/{row['pid']}/{row['v']}"


def req(step):
    return {
        "catalog": revision(),
        "client_id": uuid4().hex,
        "step": step,
        "inputs": feature(step).example,
        "parent": None,
    }


def test_catalogues_independent(client):
    items = client.get("/api/plus/catalog").raise_for_status().json()
    old = client.get("/api/lab/catalog").raise_for_status().json()
    assert old["revision"] == core.revision() != items["revision"] == revision()
    assert len(old["items"]) == len(items["items"]) == 150
    assert [r["step"] for r in items["items"]] == list(range(251, 401))
    assert len({r["group"] for r in items["items"]}) == 15
    assert len({r["target"] for r in items["items"]}) == 150
    assert len({id(t.run) for t in registry().values()}) == 150
    assert len(items["recipes"]) == 5
    assert (
        client.post(
            route(client) + "/run",
            json=req(251),
            headers={"sec-fetch-site": "cross-site"},
        ).status_code
        == 403
    )
    assert (
        client.get(route(client) + "/history?step=251&audience=public").status_code
        == 403
    )
    assert (
        client.post(
            route(client) + "/run", json=req(251) | {"catalog": old["revision"]}
        ).status_code
        == 409
    )


@pytest.mark.parametrize("step", range(251, 401))
def test_http_file_reopen_and_validation(client, step):
    base = route(client)
    request = req(step)
    saved = client.post(base + "/run", json=request).raise_for_status().json()
    report = saved["result"]
    assert report["step"] == step and report["catalog"] == revision()
    assert report["published"] is report["independent_acceptance"] is False
    assert client.post(base + "/run", json=request).json() == saved
    assert (
        client.get(base + "/history", params={"step": step}).json()["items"][0]["job"]
        == saved["job"]
    )
    record = base.replace("/plus/", "/lab/") + "/runs/" + saved["job"]
    assert client.get(record).raise_for_status().json() == saved
    pin_url = base + "/cases/" + saved["job"]
    response = client.get(
        pin_url, params={"result_sha256": report["result_sha256"]}
    ).raise_for_status()
    assert core.sha(response.content) == response.headers["x-content-sha256"]
    meta = verify(response.content, response.headers["x-manifest-sha256"])
    assert meta["step"] == step and meta["catalog_matches"]
    assert meta["files_verified"] == 2 + len(report["files"])
    with ZipFile(io.BytesIO(response.content)) as z:
        assert z.read("input.json") == core.encode(request["inputs"])
        for item in report["files"]:
            f = client.get(record + "/file/" + item["name"]).raise_for_status()
            assert (
                f.content == z.read(item["name"])
                and core.sha(f.content) == item["sha256"]
            )
    request["inputs"].pop(next(iter(request["inputs"])))
    assert client.post(base + "/run", json=request).status_code == 422


@pytest.mark.parametrize("recipe", RECIPES)
def test_lesson_binds_exact_record(client, recipe, tmp_path):
    step = RECIPES[recipe][1]
    base = route(client)
    saved = client.post(base + "/run", json=req(step)).raise_for_status().json()
    params = {
        "job": saved["job"],
        "catalog": revision(),
        "recipe": recipe,
        "result_sha256": saved["result"]["result_sha256"],
    }
    assert (
        client.post(
            base + "/lesson", json=params | {"result_sha256": "0" * 64}
        ).status_code
        == 409
    )
    assert client.post(route(client, 1) + "/lesson", json=params).status_code == 404
    assert client.post(base + "/lesson?audience=public", json=params).status_code == 403
    res = client.post(base + "/lesson", json=params).raise_for_status()
    with ZipFile(io.BytesIO(res.content)) as z:
        assert len(z.namelist()) == 6
        z.extractall(tmp_path)
    info = verify_flow(tmp_path, res.headers["x-manifest-sha256"])
    assert info["nodes"] == 4 and info["catalog_matches"]
    with ZipFile(tmp_path / "03-copy-210.zip") as z:
        script = z.read("script.txt").strip()
    with ZipFile(tmp_path / "04-subtitle-181.zip") as z:
        assert script in z.read("captions.srt")


def test_revoke_original_image_and_reject_parent_leak(client):
    base = route(client, 1)
    request = req(347)
    saved = client.post(base + "/run", json=request).raise_for_status().json()
    assert (
        client.post(base + "/run", json=req(351) | {"parent": saved["job"]}).status_code
        == 409
    )
    child = req(347) | {"parent": saved["job"]}
    saved2 = client.post(base + "/run", json=child).raise_for_status().json()
    case = base + "/cases/" + saved2["job"]
    assert client.get(case, params={"result_sha256": "0" * 64}).status_code == 409
    digest = core.sha(base64.b64decode(request["inputs"]["png"]))
    with closing(sqlite3.connect(client.root / "workspace.sqlite")) as db, db:
        db.execute("insert into rights_log(sha,scope) values(?, '撤回')", (digest,))
    assert (
        client.get(
            case, params={"result_sha256": saved2["result"]["result_sha256"]}
        ).status_code
        == 409
    )
    assert client.post(base + "/run", json=child).status_code == 409
    assert (
        client.get(
            base.replace("/plus/", "/lab/") + "/runs/" + saved["job"]
        ).status_code
        == 409
    )


def test_edit_propagation_and_pin(tmp_path):
    doc = make("mine", example("mine")["inputs"])
    folders = [tmp_path / "a", tmp_path / "b"]
    a = run_flow(doc, folders[0])
    doc["nodes"][0]["inputs"]["fresh"] *= 2
    b = run_flow(doc, folders[1])
    for before, after in zip(a["nodes"], b["nodes"], strict=True):
        assert before["input_sha256"] != after["input_sha256"]
    with pytest.raises(ValueError):
        verify_flow(folders[0], b["index_sha256"])
    with pytest.raises(FileExistsError):
        run_flow(doc, folders[0])
    (folders[1] / a["nodes"][0]["file"]).write_bytes(
        (folders[0] / a["nodes"][0]["file"]).read_bytes()
    )
    with pytest.raises(ValueError):
        verify_flow(folders[1], b["index_sha256"])


def test_empty_load_and_station_order(tmp_path):
    doc = make("power", {"loads": [{"id": s, "kw": [0, 0]} for s in "AB"]})
    assert run_flow(doc, tmp_path / "p")["nodes"][1]["step"] == 177
    inp = example("service")["inputs"]
    doc = make("service", inp)
    inp["events"][0]["start"] = 1
    run_flow(doc, tmp_path / "s")
    with ZipFile(tmp_path / "s/03-copy-210.zip") as z:
        text = z.read("script.txt").decode()
        assert "Y 平均等待 2.00分钟" in text and "X 平均等待 1.00分钟" in text
    with pytest.raises(ValueError):
        make("service", {"events": inp["events"][:1]})


@pytest.mark.parametrize(
    "path",
    [
        "missing.data.x",
        "source.unknown",
        "source.data.bad",
        "source.file.missing",
        "source.inputs.target.100",
    ],
)
def test_invalid_reference_does_not_leave_outputs(tmp_path, path):
    doc = make("mine", example("mine")["inputs"])
    doc["nodes"][1]["inputs"]["rows"][0]["value"] = {"$from": path}
    with pytest.raises(ValueError):
        run_flow(doc, tmp_path / "bad")
    assert not list(tmp_path.iterdir())


def test_cli_input_reopen_does_not_overwrite(tmp_path, capsys):
    source = tmp_path / "source.json"
    final = tmp_path / "job.zip"
    assert main(["sample", "322"]) == 0
    source.write_text(capsys.readouterr().out)
    cmd = ["run", "322", "--input", str(source), "--out", str(final)]
    assert main(cmd) == 0
    info = json.loads(capsys.readouterr().out)
    assert (
        main(cmd) == 2
        and main(["verify", str(final), "--pin", info["manifest_sha256"]]) == 0
    )
    assert main(["verify", str(final), "--pin", "0" * 64]) == 2
    with pytest.raises(ValueError):
        run_flow({"format": FORMAT, "nodes": []}, tmp_path / "flow")
    with pytest.raises(ValueError):
        verify(b"invalid", info["manifest_sha256"])
