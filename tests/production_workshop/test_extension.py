"""Round-trip real project records, check derived media and preserve the trust boundary."""

import base64
import io
import json
import sqlite3
from contextlib import closing
from uuid import uuid4
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from frametrace import production_plus
from frametrace import production_workshop as work
from frametrace.app import create_app
from frametrace.production_lab import core
from frametrace.production_workshop.__main__ import main
from frametrace.production_workshop.briefs import SCENES
from frametrace.production_workshop.packages import compare, create, read, verify
from tools import lab_intake, workshop_review


@pytest.fixture(scope="module")
def api(tmp_path_factory):
    root = tmp_path_factory.mktemp("workshop")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("FT_DEMO_BUILDS", "manual")
        with TestClient(create_app(root), headers={"x-frametrace": "local"}) as http:
            http.root = root
            http.projects = http.get("/api/projects").raise_for_status().json()
            yield http


def url(api, n=0):
    p = api.projects[n]
    return f"/api/workshop/{p['pid']}/{p['v']}"


def job(n):
    return {
        "step": n,
        "client_id": uuid4().hex,
        "catalog": work.revision(),
        "parent": None,
        "inputs": work.feature(n).example,
    }


def test_three_registries(api):
    sources = [
        api.get(f"/api/{name}/catalog").raise_for_status().json()
        for name in ("lab", "plus", "workshop")
    ]
    assert len({s["revision"] for s in sources}) == 3
    tools = [it for s in sources for it in s["items"]]
    assert [t["step"] for t in tools] == list(range(101, 551))
    assert len({t["title"] for t in tools}) == 450
    assert len({t["target"] for t in tools}) == 450
    assert len({id(t.run) for t in work.registry().values()}) == 150
    assert len(sources[2]["recipes"]) == 8
    for n in (101, 250, 251, 400, 551, False, 402.0):
        with pytest.raises(ValueError):
            work.feature(n)


@pytest.mark.parametrize("step", range(401, 551))
def test_project_roundtrip(api, step):
    endpoint = url(api)
    params = job(step)
    saved = api.post(endpoint + "/run", json=params).raise_for_status().json()
    assert saved["result"]["step"] == step and saved["origin"] == "example"
    assert (
        saved["result"]["independent_acceptance"]
        is saved["result"]["published"]
        is False
    )
    assert api.post(endpoint + "/run", json=params).json() == saved
    items = (
        api.get(endpoint + "/history", params={"step": step})
        .raise_for_status()
        .json()["items"]
    )
    assert items[0]["job"] == saved["job"]
    base = endpoint.replace("/workshop/", "/lab/") + "/runs/" + saved["job"]
    assert api.get(base).raise_for_status().json() == saved
    case = endpoint + "/cases/" + saved["job"]
    download = api.get(
        case, params={"result_sha256": saved["result"]["result_sha256"]}
    ).raise_for_status()
    assert download.headers["x-content-sha256"] == core.sha(download.content)
    data, report, files, kind = read(
        download.content, download.headers["x-manifest-sha256"]
    )
    assert kind == "case" and report == saved["result"] and data == params["inputs"]
    assert verify(download.content, download.headers["x-manifest-sha256"], rerun=True)[
        "recomputed"
    ]
    assert files and core.sha(core.encode(data)) == report["input_sha256"]
    params["inputs"].pop(next(iter(params["inputs"])))
    assert api.post(endpoint + "/run", json=params).status_code == 422


@pytest.mark.parametrize("step", SCENES)
def test_recomputed_lesson(api, step):
    endpoint = url(api)
    rec = api.post(endpoint + "/run", json=job(step)).raise_for_status().json()
    params = {
        "recipe": SCENES[step][0],
        "catalog": work.revision(),
        "job": rec["job"],
        "result_sha256": rec["result"]["result_sha256"],
    }
    assert api.post(url(api, 1) + "/lesson", json=params).status_code == 404
    assert (
        api.post(
            endpoint + "/lesson", json=params | {"result_sha256": "f" * 64}
        ).status_code
        == 409
    )
    assert (
        api.post(endpoint + "/lesson", json=params | {"recipe": "invalid"}).status_code
        == 422
    )
    assert (
        api.post(endpoint + "/lesson?audience=public", json=params).status_code == 403
    )
    response = api.post(endpoint + "/lesson", json=params).raise_for_status()
    pin = response.headers["x-manifest-sha256"]
    assert verify(response.content, pin, rerun=True)["kind"] == "lesson"
    _, report, files, _ = read(response.content, pin)
    sheet = json.loads(files["brief.json"])
    assert sheet["source"] == report["input_sha256"] and sheet["sample"] is True
    for cue in sheet["cues"]:
        val = report["data"]
        for field in cue["path"].split("."):
            val = val[int(field)] if isinstance(val, list) else val[field]
        assert val == cue["value"] and cue["display"].encode() in files["brief.svg"]
        assert (
            cue["text"].encode() in files["brief.txt"]
            and cue["text"].encode() in files["brief.srt"]
        )


def test_input_change_propagates():
    task = work.feature(421)
    before = create(task, task.example, brief=True)
    after = create(task, task.example | {"demand": 45}, brief=True)
    diff = compare(before[:2], after[:2])
    assert diff["inputs"] == ["demand"] and "makeup_m3h" in diff["outputs"]
    assert after[2]["data"]["return_m3h"] == 45 and after[2]["data"]["makeup_m3h"] == 0
    assert {"brief.json", "brief.txt", "brief.srt", "brief.svg"} <= set(
        diff["artifacts"]
    )
    with pytest.raises(ValueError):
        compare(before[:2], create(work.feature(431), work.feature(431).example)[:2])


def test_rail_contains_real_translation_buffer():
    task = work.feature(461)
    result, files = work.execute(task, task.example)
    cam = json.loads(files["rail.gltf"])
    params = json.loads(files["camera-input.json"])
    assert params["positions"] == result["data"]["positions"]
    assert params["fps"] == result["data"]["fps"]
    assert cam["accessors"][1]["count"] == len(params["positions"])
    assert work.execute(work.feature(470), params)[1]["rail.gltf"] == files["rail.gltf"]


def test_scope_and_revocation(api):
    root = url(api, 1)
    params = job(491)
    assert (
        api.post(
            root + "/run", json=params, headers={"sec-fetch-site": "cross-site"}
        ).status_code
        == 403
    )
    assert (
        api.post(
            root + "/run", json=params | {"catalog": production_plus.revision()}
        ).status_code
        == 409
    )
    row = api.post(root + "/run", json=params).raise_for_status().json()
    link = root + "/cases/" + row["job"]
    digest = row["result"]["result_sha256"]
    assert api.get(link, params={"result_sha256": "0" * 64}).status_code == 409
    assert (
        api.get(
            link, params={"result_sha256": digest, "audience": "public"}
        ).status_code
        == 403
    )
    assert (
        api.post(root + "/run", json=job(421) | {"parent": row["job"]}).status_code
        == 409
    )
    child = job(491) | {"parent": row["job"]}
    child["inputs"]["ratio"] = 4
    child_row = api.post(root + "/run", json=child).raise_for_status().json()
    assert child_row["parent"] == row["job"]
    assert (
        api.post(root + "/run", json=params | {"inputs": child["inputs"]}).status_code
        == 409
    )
    source = core.sha(base64.b64decode(params["inputs"]["wav"]))
    with closing(sqlite3.connect(api.root / "workspace.sqlite")) as db, db:
        db.execute("insert into rights_log(sha,scope) values(?, '撤回')", (source,))
    assert api.post(root + "/run", json=child).status_code == 409
    assert api.get(link, params={"result_sha256": digest}).status_code == 409
    assert (
        api.get(
            root.replace("/workshop/", "/lab/") + "/runs/" + child_row["job"]
        ).status_code
        == 409
    )


@pytest.mark.parametrize(
    "brief,key",
    [
        (False, "input.json"),
        (False, "result.json"),
        (True, "brief.svg"),
        (True, "case.zip"),
    ],
)
def test_exact_bytes(brief, key):
    task = work.feature(511)
    raw, pin, _ = create(task, task.example, brief=brief)
    with pytest.raises(ValueError):
        verify(raw, "a" * 64)
    out = io.BytesIO()
    with ZipFile(io.BytesIO(raw)) as z, ZipFile(out, "w") as target:
        for n in z.namelist():
            target.writestr(n, z.read(n) + (b" " if n == key else b""))
    with pytest.raises(ValueError):
        verify(out.getvalue(), pin)


def test_cli(tmp_path, capsys):
    data = tmp_path / "inputs.json"
    out = tmp_path / "case.zip"
    assert main(["sample", "471"]) == 0
    data.write_text(capsys.readouterr().out)
    cmd = ["run", "471", "--input", str(data), "--out", str(out)]
    assert main(cmd) == 0
    pin = json.loads(capsys.readouterr().out)["pin"]
    assert main(["verify", str(out), "--pin", pin, "--rerun"]) == 0
    prev = out.read_bytes()
    assert main(cmd) == 2 and out.read_bytes() == prev


def test_offline_reopen(tmp_path):
    page = tmp_path / "index.html"
    assert workshop_review.main(["pack", "--out", str(page)]) == 0
    payload = json.loads(
        page.read_text().split('id="payload">')[1].split("</script>")[0]
    )
    assert len(payload["items"]) == 150 and payload["scope"] == workshop_review.scope()
    for item in payload["items"]:
        assert (
            verify(base64.b64decode(item["bundle"]), item["pin"])["step"]
            == item["step"]
        )
    doc = {k: payload[k] for k in ("format", "scope")} | {
        "independent_acceptance": False,
        "records": {},
    }
    path = tmp_path / "observations.json"
    path.write_bytes(core.encode(doc))
    assert workshop_review.main(["inspect", str(path)]) == 0
    for change in ({"scope": lab_intake.scope()}, {"independent_acceptance": True}):
        path.write_bytes(core.encode(doc | change))
        assert workshop_review.main(["inspect", str(path)]) == 2
