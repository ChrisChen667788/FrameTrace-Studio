"""Check rejected payloads at CLI and HTTP boundaries with fictional marker text."""

import json
from uuid import uuid4

from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.production_lab import core
from frametrace.production_lab.__main__ import main


def tainted(marker):
    # Keep the public input contract so the invalid content reaches the inner
    # operation instead of failing at a generic shape filter.
    for step in (201, 214, 215, 224, 225, 231, 243, 249, 250):
        obj = core.feature(step).example
        if step == 201:
            obj["pages"][0]["body"] = marker
        elif step == 214:
            obj["records"][0]["fields"]["memo"] = marker
            obj["mask"] = obj["allow"]
        elif step == 215:
            obj["frames"][0]["content"] = marker
            obj["frames"][0]["frame"] = -1
        elif step == 224:
            obj["channels"]["seedream"]["image"] = "data:image/png;base64," + marker
        elif step == 225:
            obj["ratings"]["B"]["light"] = marker
        elif step == 231:
            obj["jobs"][0]["after"] = [marker]
        elif step == 243:
            obj["received"][0]["content"] = marker
            obj["expected"][0]["sha"] = "invalid"
        elif step == 249:
            obj["remote"]["S2"] = marker
            del obj["local"]["S1"]
        else:
            obj["submitted"][0]["target"] = marker
        core.validate(core.feature(step), obj)
        yield step, obj


def test_rejected_inputs_not_echoed_in_http_history_cli_or_logs(
    tmp_path, monkeypatch, caplog, capsys
):
    marker = "NotARealPerson-" + uuid4().hex
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    tmp_input = tmp_path / "payload.json"
    destination = tmp_path / "draft"
    with TestClient(
        create_app(tmp_path / "clean"), headers={"x-frametrace": "local"}
    ) as api:
        project = api.get("/api/projects").raise_for_status().json()[0]
        route = f"/api/lab/{project['pid']}/{project['v']}"
        for step, obj in tainted(marker):
            tmp_input.write_text(json.dumps(obj))
            assert (
                main(
                    [
                        "run",
                        str(step),
                        "--input",
                        str(tmp_input),
                        "--out",
                        str(destination),
                    ]
                )
                == 2
            )
            capture = capsys.readouterr()
            assert capture.err.strip() and marker not in capture.err + capture.out
            assert not destination.exists()
            reply = api.post(
                route + "/run",
                json={
                    "catalog": core.revision(),
                    "client_id": uuid4().hex,
                    "step": step,
                    "inputs": obj,
                    "parent": None,
                },
            )
            assert reply.status_code == 422 and marker not in reply.text
            history = (
                api.get(route + "/history", params={"step": step})
                .raise_for_status()
                .json()
            )
            assert not history["items"]
    assert marker not in caplog.text


def test_pack_is_private_even_when_field_export_is_reduced(tmp_path, capsys):
    item = core.feature(214)
    marker = "SOURCE-ONLY-" + uuid4().hex
    d = item.example
    d["records"][0]["fields"]["memo"] = marker
    src = tmp_path / "input.json"
    src.write_text(json.dumps(d), encoding="utf-8")
    destination = tmp_path / "private"
    assert main(["run", "214", "--input", str(src), "--out", str(destination)]) == 0
    assert marker in (destination / "input.json").read_text()
    assert marker not in capsys.readouterr().out
    for name in ("reduced.json", "result.json", "manifest.json"):
        assert marker not in (destination / name).read_text()
