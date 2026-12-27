"""Release chain · a cached download remains conditional on current approval."""

import hashlib
import io
import json
import zipfile
from datetime import date

from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.store import Store


def test_clearance_revalidation_and_revocation(tmp_path):
    root = tmp_path / "isolated"
    initial = Store(root)
    initial.close()
    pid = initial.listing()[0]["pid"]
    part = (root / pid / "1/model.step").read_bytes()
    source = hashlib.sha256(b"synthetic supplementary drawing").hexdigest()
    until = date.today().isoformat()
    studio = f"/api/studio/{pid}/1"
    handoff = f"/api/handoff/{pid}/1"
    with TestClient(create_app(root), headers={"x-frametrace": "local"}) as client:

        def run(name, expected=200, **fields):
            response = client.post(studio + "/run/" + name, json=fields)
            assert response.status_code == expected, response.text[:210]
            return response.json()

        def register(action):
            return run(
                "v102", hash=source, action=action, until=until, proof="样件内部回归"
            )["result"]["data"]["state"]

        def review():
            state = client.get(handoff).raise_for_status().json()
            assert not state["review"] and not state["block"]
            client.post(
                handoff + "/review",
                json=dict(
                    audience="甲组",
                    reviewer="陈",
                    media=True,
                    technical=True,
                    rights=True,
                    sequence=state["sequence"],
                    artifact=state["artifact"],
                    until=until,
                ),
            ).raise_for_status()

        def package():
            token = run("v116", **approval)["result"]["data"]["token"]
            run("v117", 422, token=token, audience="乙组")
            row = run("v117", token=token, audience="甲组")
            url = studio + "/runs/" + row["rid"] + "/delivery.zip"
            with zipfile.ZipFile(
                io.BytesIO(client.get(url).raise_for_status().content)
            ) as z:
                assert set(z.namelist()) == {"delivery.json", "model.step"}
                assert z.read("model.step") == part
                receipt = json.loads(z.read("delivery.json"))
                assert receipt["audience"] == "甲组"
                assert receipt["artifact"] == hashlib.sha256(part).hexdigest()
            return token, url

        approval = dict(
            author="孙", reviewer="陈", audience="甲组", extra=source, confirmed=True
        )
        assert run("v103", additional=source)["result"]["data"]["restricted"] == 1
        review()
        run("v116", 422, **approval)
        assert register("允许展示") == "允许展示"
        assert run("v103", additional=source)["result"]["data"]["restricted"] == 0
        run("v116", 422, **(approval | dict(author="陈")))
        _, first = package()
        assert register("撤回") == "已撤回"
        assert client.get(first).status_code == 422
        register("允许展示")
        assert client.get(first).status_code == 422
        _, second = package()
        client.post(
            f"/api/desk/{pid}/evidence",
            json=dict(
                v=1,
                object="项目",
                category="厂商",
                source="样例资料",
                rights="允许展示",
            ),
        ).raise_for_status()
        assert client.get(second).status_code == 422
        review()
        assert client.get(second).status_code == 422
        third_token, third = package()
        run("v118", token=third_token, reason="接收范围调整", confirm=True)
        assert client.get(third).status_code == 422
        run("v118", 422, token=third_token, reason="重复撤回", confirm=True)
        token, url = package()
        data = client.get(f"/api/p/{pid}").raise_for_status().json()["data"]
        data["title"] = "新图纸修订"
        assert (
            client.put(f"/api/p/{pid}/1", json=data).raise_for_status().json()["v"] == 2
        )
        assert client.get(url).status_code == 409
        run("v117", 409, token=token, audience="甲组")
