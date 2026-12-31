"""Only local ASGI and synthetic images. No production workspace or model call."""

import base64
import io
import sqlite3

import pytest
from fastapi.testclient import TestClient
from PIL import Image, PngImagePlugin

from frametrace.app import create_app
from frametrace.art_review.scene import PROVIDERS, digest, unbox


def png(i, tag="synthetic"):
    image = Image.new("RGB", (40, 32), (i, 13, 21))
    image.paste((12, 33, 55), (0, 0, 8, 8))
    data = io.BytesIO()
    note = PngImagePlugin.PngInfo()
    note.add_text("note", tag)
    image.save(data, "PNG", pnginfo=note)
    return "data:image/png;base64," + base64.b64encode(data.getvalue()).decode("ascii")


def sha(data):
    return digest(unbox(data)[1])


def photo(key, i=1, kind="original", tag="synthetic"):
    return {"id": key, "kind": kind, "image": png(i, tag)}


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        projects = client.get("/api/projects").raise_for_status().json()
        paths = ["/api/director/{pid}/{v}".format(**p) for p in projects]
        yield client, paths[0], paths[1]


def post(client, url, body, expected=200):
    response = client.post(url, json=body)
    assert response.status_code == expected, response.text[:150]
    return response.json()


def rights(client, prefix, h, scope):
    return post(
        client,
        prefix.replace("director", "studio") + "/run/v102",
        {"hash": h, "action": scope, "proof": "合成许可回归", "until": "2099-12-31"},
    )


def evidence(client, prefix, h):
    target = {"equipment": "P01", "revision": "R2"}
    return post(
        client,
        prefix + "/evidence",
        target
        | {
            "sources": [
                target | {"id": "a", "kind": "site", "sha256": h, "page": 1, "line": 3}
            ],
            "claims": [
                {"id": "p", "claim": "exterior", "text": "外壳为蓝色。", "refs": ["a"]}
            ],
        },
    )


def test_casefold_alias_ambiguity_and_missing(project):
    c, prefix, other = project
    url = prefix + "/photos"
    uploads = [
        photo("ＣＡＭ 一"),
        photo("cam 一"),
        photo("same"),
        photo("TAG", 2),
        photo("tag", 3),
        photo("draft", 4, "concept"),
        photo("same", 5, "concept"),
    ]
    response = post(c, url + "/import", {"photos": uploads})
    assert response["added"] == 6 and response["deduplicated"] == 1
    assert (
        response["originals"] == 3
        and response["concepts"] == 2
        and response["identifiers"] == 4
    )
    wanted = {"wanted": ["CAM 一", "sAme", "TaG", "draft", "absent"]}
    result = post(c, url + "/lookup", wanted)
    assert result["matched"] == {"cam 一": sha(png(1)), "same": sha(png(1))}
    assert result["missing"] == ["draft", "absent"] and result["conflicts"] == ["tag"]
    alias, mixed, conflict, concept, missing = result["items"]
    assert alias["aliases"] == ["same"] and mixed["quarantined"] == 1
    assert (
        conflict["state"] == "conflict"
        and not conflict["sha256"]
        and len(conflict["choices"]) == 2
    )
    assert concept["state"] == "concept" and concept["concepts"] == [sha(png(4))]
    assert missing["state"] == "missing"
    assert not post(c, other + "/photos/lookup", wanted)["matched"]
    for key, i, kind in [
        ("tag", 2, "original"),
        ("draft", 4, "concept"),
        ("same", 5, "concept"),
    ]:
        ref = {"id": key, "sha256": sha(png(i))}
        assert post(c, url + "/preview", ref)["kind"] == kind
        post(c, url + "/original", ref, 422)
    post(c, url + "/lookup", {"wanted": ["a", "A"]}, 422)


def test_foreign_or_tampered_original_and_revocation(project):
    c, prefix, other = project
    url = prefix + "/photos"
    post(c, url + "/import", {"photos": [photo("A")]})
    ref = {"id": "A", "sha256": sha(png(1))}
    assert post(c, url + "/original", ref)["original"] == png(1)
    assert post(c, url + "/preview", ref)["preview"] != png(1)
    post(c, url + "/original", ref | {"sha256": sha(png(2))}, 422)
    post(c, other + "/photos/original", ref, 422)
    rights(c, prefix, ref["sha256"], "撤回")
    post(c, url + "/original", ref, 422)
    post(c, url + "/preview", ref, 422)


def test_relabelled_concept_blocks_old_aliases_and_evidence(project):
    c, prefix, _ = project
    url = prefix + "/photos"
    h = sha(png(1))
    post(c, url + "/import", {"photos": [photo("A")]})
    rights(c, prefix, h, "允许展示")
    assert evidence(c, prefix, h)["state"] == "review"
    post(
        c,
        url + "/import",
        {
            "photos": [
                photo("B", 1, "concept", "different"),
                photo("C", 1, tag="new header"),
            ]
        },
    )
    report = post(c, url + "/lookup", {"wanted": ["a", "B", "c"]})
    assert not report["matched"] and all(
        r["state"] == "concept" for r in report["items"]
    )
    assert evidence(c, prefix, h)["claims"][0]["issues"][0]["code"] == "concept"
    thumb = post(c, url + "/preview", {"id": "a", "sha256": h})["preview"]
    rights(c, prefix, sha(thumb), "允许展示")
    assert evidence(c, prefix, sha(thumb))["state"] == "blocked"
    assert not post(c, url + "/import", {"photos": [photo("A")]})["originals"]


def test_anonymous_review_and_provenance(project, tmp_path):
    c, prefix, _ = project
    url = prefix + "/photos"
    post(c, url + "/import", {"photos": [photo("底图")]})
    images = {k: png(i, k) for i, k in enumerate(PROVIDERS, 2)}
    ref = {"id": "底图", "sha256": sha(png(1))}
    body = ref | {
        "images": images,
        "camera": "固定正面",
        "prompt": "设备展示",
        "constraints": "保留左上角",
        "protected": [[0, 0, 8, 8]],
    }
    post(c, url + "/review", body | {"images": {"codex": images["codex"]}}, 422)
    report = post(c, url + "/review", body)
    assert report["referenceSha256"] == ref["sha256"] and not report["sent"]
    assert report["status"] == "review" and len(report["cards"]) == 3
    assert all("provider" not in card and card["preview"] for card in report["cards"])
    path = next(tmp_path.glob("*/art-review/*/art-review.sqlite"))
    db = sqlite3.connect(path)
    try:
        assert {r[0] for r in db.execute("SELECT checksum FROM candidates")} == set(
            map(sha, images.values())
        )
        assert (
            db.execute("SELECT contract FROM reviews").fetchone()[0]
            == report["contract"]
        )
    finally:
        db.close()
    assert (
        c.get(prefix + "/latest").raise_for_status().json()["last"]["batch"]
        == report["batch"]
    )
    for h in [sha(images["codex"]), sha(report["cards"][0]["preview"])]:
        rights(c, prefix, h, "允许展示")
        assert evidence(c, prefix, h)["state"] == "blocked"
    post(c, url + "/import", {"photos": [photo("误标", 2)]})
    assert (
        post(c, url + "/lookup", {"wanted": ["误标"]})["items"][0]["state"] == "concept"
    )
    post(c, url + "/import", {"photos": [photo("底图", 6)]})
    post(c, url + "/review", body, 422)


def test_guarded_ingest_is_atomic(project):
    c, prefix, _ = project
    url = prefix + "/photos"
    for bad in [
        photo("../path"),
        photo("a", kind="unverified"),
        photo("x") | {"sha256": "pretend"},
        photo("a") | {"image": "invalid"},
    ]:
        post(c, url + "/import", {"photos": [photo("OK"), bad]}, 422)
    assert c.get(url).raise_for_status().json()["identifiers"] == 0
    payload = {"photos": [photo("OK")]}
    post(c, url.replace("/1/photos", "/0/photos") + "/import", payload, 409)
    assert (
        c.post(
            url + "/import", json=payload, headers={"sec-fetch-site": "cross-site"}
        ).status_code
        == 403
    )
