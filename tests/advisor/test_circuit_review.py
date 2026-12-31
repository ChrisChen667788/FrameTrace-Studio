"""Real project API → x602 → slurry review → circuit → internal artifacts."""

import hashlib
from copy import deepcopy
from datetime import date, timedelta
from xml.etree import ElementTree as ET

import pytest

from frametrace.slurry_balance import example
from frametrace.studio_ops import v102

from .conftest import new_project
from .test_integration import examples, execute, post
from .test_slurry_review import file, prepare, source


def worksheet(client, pid, scale=1):
    data = example()
    for stream in data["streams"]:
        stream["kg_s"] *= scale
    return post(client, pid, "slurry", prepare(source(client, pid, data)))


def request_body(client, pid):
    row = execute(
        client,
        pid,
        {
            "task": "核验返料闭路",
            "manual": ["plant_circuit"],
            "inputs": examples(client, "plant_circuit"),
        },
    )
    record = file(client, pid, row, "advisor.json").json()["steps"][0]["circuit"]
    return {
        "rid": row["rid"],
        "basis": record["basis"],
        "flow": record["source"],
        "theme": "graphite",
        "binding": {
            "review": worksheet(client, pid)["rid"],
            "boundary": "separator",
            "edges": {
                "feed": ["mill", "separator"],
                "under": ["separator", "mill"],
                "over": ["separator", "mix"],
            },
        },
    }


def inspect_preview(client, pid, body, scale):
    row = post(client, pid, "circuit", body)
    report = file(client, pid, row, "circuit.json").json()
    assert report == row["result"]["data"]
    assert report["source_run"] == body["rid"] and report["binding"] == body["binding"]
    assert report["audit"]["ok"] and report["internal_only"]
    assert not any(
        report[k] for k in ("approved", "independent_acceptance", "demo", "changed")
    )
    assert file(client, pid, row, "cues.json").json() == {
        k: report[k] for k in ("cues", "quiz", "material")
    }
    cues = {c["key"]: c for c in report["cues"]}
    assert len(cues) == len(report["cues"]) == 4
    edges = {(c["from"], c["to"]): c for c in cues.values()}
    quiz = report["quiz"]
    assert len(quiz) == 4
    assert any(
        q["cue"] == edges["separator", "mill"]["key"] and q["answer"] == "mill"
        for q in quiz
    )
    images = {}
    for name in ("motion.svg", "still.svg"):
        images[name] = file(client, pid, row, name).content
        svg = ET.fromstring(images[name])
        assert len(svg.findall(".//{*}g[@id='motion']/{*}use")) == (
            4 if name == "motion.svg" else 0
        )
        assert {
            p.get("id"): (p.get("data-from"), p.get("data-to"), p.get("data-kind"))
            for p in svg.findall(".//{*}path[@data-from]")
        } == {k: (c["from"], c["to"], c["kind"]) for k, c in cues.items()}
        lines = {
            g.get("data-edge"): "".join(g.itertext())
            for g in svg.findall(".//{*}g[@data-edge]")
        }
        for stream in example()["streams"]:
            key = stream["id"]
            edge = body["binding"]["edges"][key]
            cue = edges[tuple(edge)]
            rate = f"{stream['kg_s'] * scale} kg/s"
            pct = f"{stream['solids_pct']}%"
            caption = f"{key} · {rate} · 含固率 {pct}"
            assert all(
                caption in s for s in (cue["spoken"], cue["screen"], lines[cue["key"]])
            )
            assert any(
                q["cue"] == cue["key"]
                and q["answer"] == f"{rate} · {pct}"
                and q.get("source") == stream["source"]
                for q in quiz
            )
    return report, images


def test_rebind_and_theme_preserve_source(client, pid):
    body = request_body(client, pid)
    old, base = inspect_preview(client, pid, body, 1)
    dark, midnight = inspect_preview(client, pid, {**body, "theme": "midnight"}, 1)
    for key in ("content_sha256", "material", "cues", "quiz"):
        assert dark[key] == old[key]
    for name in base:
        assert ET.fromstring(base[name]).find("{*}rect").get("fill") != ET.fromstring(
            midnight[name]
        ).find("{*}rect").get("fill")
    updated = deepcopy(body)
    updated["binding"]["review"] = worksheet(client, pid, 2)["rid"]
    new, graphics = inspect_preview(client, pid, updated, 2)
    assert new["content_sha256"] != old["content_sha256"]
    assert new["material"]["basis"] != old["material"]["basis"]
    assert all(b"100 kg/s" not in raw for raw in graphics.values())
    assert inspect_preview(client, pid, body, 1) == (old, base)


def test_broken_loop_suppresses_stale_artifacts_then_recovers(client, pid):
    body = request_body(client, pid)
    expected = inspect_preview(client, pid, body, 1)
    broken = deepcopy(body)
    broken["flow"]["recycle"][0].reverse()
    row = post(client, pid, "circuit", broken)
    report = file(client, pid, row, "circuit.json").json()
    assert report["changed"] and not report["audit"]["ok"]
    assert report["binding"] is None
    forged = {**broken, "binding": {**body["binding"], "kg_s": 999}}
    post(client, pid, "circuit", forged, 422)
    assert report["material"] is None and report["cues"] == report["quiz"] == []
    assert "kg/s" not in str(report) and len(row["files"]) == 1
    for name in ("motion.svg", "still.svg", "cues.json"):
        assert client.get(
            f"/api/studio/{pid}/1/runs/{row['rid']}/{name}"
        ).status_code in {403, 404, 422}
    assert inspect_preview(client, pid, body, 1) == expected
    broken["flow"]["recycle"] = [["mix", "mill"]]
    post(client, pid, "circuit", broken, 422)


def test_only_current_same_project_receipts(client, pid):
    body = request_body(client, pid)
    other = new_project(client)
    post(client, other, "circuit", body, 422)
    binding = body["binding"]
    for bad in (
        worksheet(client, other)["rid"],
        body["rid"],
        post(client, pid, "slurry", prepare(source(client, pid)))["rid"],
    ):
        post(
            client, pid, "circuit", {**body, "binding": {**binding, "review": bad}}, 422
        )
    post(client, pid, "circuit", {**body, "basis": "0" * 64}, 422)
    post(client, pid, "circuit", {**body, "rid": source(client, pid)["rid"]}, 422)
    project = client.get(f"/api/p/{pid}").raise_for_status().json()["data"]
    project["title"] = "修订工艺"
    assert (
        client.put(f"/api/p/{pid}/1", json=project).raise_for_status().json()["v"] == 2
    )
    post(client, pid, "circuit", body, 409)
    post(client, pid, "circuit", body, 422, version=2)


def test_invalid_flow_claims_and_unbalanced_material(client, pid):
    body = request_body(client, pid)
    binding = body["binding"]
    edges = binding["edges"]
    for override in (
        {"approved": True},
        {"material": {"kg_s": 999}},
        {"flow": {**body["flow"], "kg_s": 999}},
        {"binding": {**binding, "kg_s": 999}},
        {"theme": "custom"},
    ):
        post(client, pid, "circuit", {**body, **override}, 422)
    for invalid in (
        {**edges, "under": edges["over"]},
        {**edges, "feed": edges["under"], "under": edges["feed"]},
        {**edges, "over": ["mix", "float"]},
        {"feed": edges["feed"]},
    ):
        post(
            client,
            pid,
            "circuit",
            {**body, "binding": {**binding, "edges": invalid}},
            422,
        )
    sheet = example()
    sheet["streams"][2]["solids_pct"] = 30
    proof = post(client, pid, "slurry", prepare(source(client, pid, sheet)))
    assert not proof["result"]["data"]["consistent"]
    post(
        client,
        pid,
        "circuit",
        {**body, "binding": {**binding, "review": proof["rid"]}},
        422,
    )


@pytest.mark.parametrize("filename", ["advisor.json", "review.json"])
def test_tampered_receipt(client, pid, filename):
    body = request_body(client, pid)
    rid = body["rid"] if filename == "advisor.json" else body["binding"]["review"]
    (client.workspace / pid / "studio" / rid / filename).write_bytes(b"{}")
    post(client, pid, "circuit", body, 422)


def test_expiry_of_bound_review_blocks_derivative(client, pid, monkeypatch):
    body = request_body(client, pid)
    raw = file(client, pid, {"rid": body["binding"]["review"]}, "review.json").content
    today = date.today()
    client.post(
        f"/api/studio/{pid}/1/run/v102",
        json={
            "hash": hashlib.sha256(raw).hexdigest(),
            "action": "仅内部",
            "until": today.isoformat(),
            "proof": "限当日复核教学材料",
        },
    ).raise_for_status()
    row = post(client, pid, "circuit", body)
    url = f"/api/studio/{pid}/1/runs/{row['rid']}/motion.svg"
    assert client.get(url).status_code == 200

    class Tomorrow(date):
        @classmethod
        def today(cls):
            return today + timedelta(days=1)

    monkeypatch.setattr(v102, "date", Tomorrow)
    post(client, pid, "circuit", body, 422)
    assert client.get(url).status_code in {403, 422}


def test_unbound_reroute_regenerates_quiz_without_figures(client, pid):
    body = request_body(client, pid)
    body["flow"]["recycle"] = [["float", "mix"]]
    body["binding"] = None
    row = post(client, pid, "circuit", body)
    report = file(client, pid, row, "circuit.json").json()
    assert report["changed"] and report["audit"]["ok"]
    assert report["material"] is None and "kg/s" not in str(report["cues"])
    (question,) = report["quiz"]
    (cue,) = [c for c in report["cues"] if c["kind"] == "recycle"]
    assert question["cue"] == cue["key"] and question["answer"] == cue["to"] == "mix"
    assert "float" in question["question"]
    assert b"kg/s" not in file(client, pid, row, "motion.svg").content
