"""Real local planning, workshop history, review and export checks."""

from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from frametrace.slurry_balance import example

from .conftest import new_project
from .test_integration import execute, post


def source(client, pid, data=None):
    request = {"task": "核对矿浆质量平衡", "manual": ["plant_slurry"]}
    if data is None:
        request["demo"] = True
    else:
        request["inputs"] = {"plant_slurry": data}
    return execute(client, pid, request)


def prepare(row, role="入门讲解"):
    sheet = row["result"]["data"]["steps"][0]["worksheet"]
    return {
        "rid": row["rid"],
        "basis": sheet["basis"],
        "audience": role,
        "draft": [
            {k: line[k] for k in ("key", "spoken", "screen")}
            for line in sheet["lessons"][role]
        ],
    }


def file(client, pid, row, name):
    url = f"/api/studio/{pid}/1/runs/{row['rid']}/{name}"
    assert client.get(url + "?audience=external").status_code == 403
    return client.get(url + "?audience=internal").raise_for_status()


def reference(body):
    return {
        "record": "LAB-1",
        "basis": body["basis"],
        "kg_s": {
            key: {"in": mass, "out": mass, "residual": "0.000"}
            for key, mass in [("total", "100"), ("solid", "40"), ("liquid", "60")]
        },
    }


@pytest.mark.parametrize("role", ["入门讲解", "技术复核"])
def test_preview_artifacts(client, pid, role):
    data = example()
    row = source(client, pid, data)
    proof = prepare(row, role)
    proof["reference"] = reference(proof)
    saved = post(client, pid, "slurry", proof)
    assert file(client, pid, row, "advisor.json").json()["internal_only"]
    report = file(client, pid, saved, "review.json").json()
    assert (
        report["worksheet"] == data
        and not report["independent_acceptance"]
        and not report["approved"]
    )
    assert report["consistent"] and not report["demo"]
    lines = report["lines"]
    for i, r in enumerate(data["streams"], 2):
        assert lines[i]["evidence"] == r["source"]
    assert file(client, pid, saved, "narration.txt").content.decode().splitlines() == [
        l["spoken"] for l in lines
    ]
    root = ET.fromstring(file(client, pid, saved, "balance.svg").content)
    values = {
        (n.get("data-phase"), n.get("data-field")): n.text
        for n in root.iter()
        if n.get("data-phase")
    }
    assert len(values) == 9
    assert all(
        v == report["balance"]["totals"][k][part] for (k, part), v in values.items()
    )


@pytest.mark.parametrize(
    ("channel", "index", "wrong"),
    [
        ("screen", 2, "100 t/h"),
        ("spoken", 3, "底流含固率为 71%。"),
        ("spoken", 4, "萤石品位 20%。"),
        ("screen", 6, "固相 · 差额 4 kg/s"),
        ("key", 3, "S003"),
    ],
)
def test_conflict_retains_original(client, pid, channel, index, wrong):
    row = source(client, pid)
    body = prepare(row)
    original = deepcopy(body)
    body["draft"][index][channel] = wrong
    saved = post(client, pid, "slurry", body)
    assert [f["name"] for f in saved["files"]] == ["review.json"]
    result = file(client, pid, saved, "review.json").json()
    (issue,) = result["issues"]
    assert (
        issue["position"] == index + 1
        and issue["actual"] == wrong
        and issue["channel"] == channel
    )
    assert not result["consistent"] and result["demo"]
    assert post(client, pid, "slurry", original)["result"]["data"]["consistent"]


def test_phase_errors_stop_drawing(client, pid):
    data = example()
    data["streams"][2]["solids_pct"] = 30
    parent = source(client, pid, data)
    saved = post(client, pid, "slurry", prepare(parent, "技术复核"))
    assert saved["result"]["data"]["over_limit"] == ["固相", "液相"]
    assert len(saved["files"]) == 1
    proof = file(client, pid, saved, "review.json").json()
    assert "总量在容差内" in proof["lines"][-1]["spoken"]
    assert "-6" in proof["lines"][-3]["screen"]
    assert "3600" in proof["lines"][-2]["spoken"]


@pytest.mark.parametrize("phase", ["solid", "liquid", "total"])
@pytest.mark.parametrize("column", ["in", "out", "residual"])
def test_reference_cells(client, pid, phase, column):
    body = prepare(source(client, pid))
    body["reference"] = reference(body)
    body["reference"]["kg_s"][phase][column] = "0.00000000000000000001"
    row = post(client, pid, "slurry", body)
    assert row["result"]["data"]["issues"][0]["channel"] == "reference"
    assert len(row["files"]) == 1


def test_provenance_and_schema(client, pid):
    row = source(client, pid)
    body = prepare(row)
    post(client, new_project(client), "slurry", body, 422)
    post(client, pid, "slurry", {**body, "basis": "0" * 64}, 422)
    post(client, pid, "slurry", {**body, "audience": "公开"}, 422)
    post(client, pid, "slurry", {**body, "reference": {}}, 422)
    post(client, pid, "slurry", {**body, "draft": [None]}, 422)
    post(client, pid, "slurry", {**body, "approved": True}, 422)
    ref = reference(body)
    ref["basis"] = "0" * 64
    post(client, pid, "slurry", {**body, "reference": ref}, 422)
    for draft in (body["draft"][:-1], body["draft"] * 2, list(reversed(body["draft"]))):
        assert not post(client, pid, "slurry", {**body, "draft": draft})["result"][
            "data"
        ]["consistent"]
    path = client.workspace / pid / "studio" / row["rid"] / "advisor.json"
    path.write_bytes(b"{}")
    post(client, pid, "slurry", body, 422)


def test_absent_window_stops_chain(client, pid):
    data = example()
    del data["streams"][0]["start"]
    steps = source(client, pid, data)["result"]["data"]["steps"]
    assert steps[0]["status"] == "invalid" and "start" in steps[0]["note"]
    assert "worksheet" not in steps[0]
