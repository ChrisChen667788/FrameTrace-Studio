"""Exercise all 11 delivery increments against the local database and real media."""

from datetime import date
from io import BytesIO
from zipfile import ZipFile
import json, subprocess, sys

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from PIL import Image

from frametrace.projects import extract, sample
from frametrace.store import Store
from frametrace import handoff
from frametrace.handoff_io import proxy, sha

API = "/api/handoff"


@pytest.fixture(scope="module")
def lab(tmp_path_factory):
    store = Store(tmp_path_factory.mktemp("exchange"))
    app = FastAPI()
    handoff.mount(app, lambda: store)

    @app.exception_handler(ValueError)
    @app.exception_handler(KeyError)
    async def handle(_, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    with TestClient(app) as http:
        yield store, http
    store.close()


def build(store, pid):
    job = store.submit(pid, 1)
    if job:
        job.result(timeout=180)
    view = store.view(pid)
    assert view["status"] == "ready", view["error"]
    return store.root / pid / "1"


def movie(store):
    p = extract("内训", ["第一镜<script>。第二镜细节。"])
    p.voice = False
    pid = store.create(p)
    return f"{API}/{pid}/1", build(store, pid)


def png(color="red"):
    buf = BytesIO()
    Image.new("RGB", (80, 40), color).save(buf, "PNG")
    return buf.getvalue()


def inspect(http, data, name="x.zip"):
    return http.post(API + "/inspect", files={"file": (name, data)})


def load(http, data, expected=None):
    return http.post(
        API + "/import",
        files={"file": ("x.zip", data)},
        data={"expected": expected or sha(data)},
    )


def test_receive_grades(lab):
    store, http = lab
    _, root = movie(store)
    assert (
        inspect(http, (root / "movie.mp4").read_bytes(), "片.mp4").json()["width"]
        == 1280
    )
    assert inspect(http, "测试".encode(), "讲.md").json()["kind"] == "script"
    assert inspect(http, b"not video", "片.mp4").status_code == 422
    z = (root / "bundle.zip").read_bytes()
    assert inspect(http, z).json()["project"] == "film"
    for name in ["../jump", "fake.py", "project.json"]:
        buf = BytesIO()
        with ZipFile(BytesIO(z)) as a, ZipFile(buf, "w") as out:
            for path in a.namelist():
                if path != name:
                    out.writestr(path, a.read(path))
            out.writestr(name, b"extra")
        assert inspect(http, buf.getvalue()).status_code == 422


def test_import_bundle(lab):
    store, http = lab
    for cad in [True, False]:
        p = sample("flange") if cad else extract("讲解", ["图示。"])
        if not cad:
            p.voice = False
            p.shots[0].asset = sha(png()) + ".png"
        pid = store.create(p)
        if not cad:
            folder = store.root / pid / "assets"
            folder.mkdir(parents=True, exist_ok=True)
            (folder / p.shots[0].asset).write_bytes(png())
        blob = (build(store, pid) / "bundle.zip").read_bytes()
        assert load(http, blob, "wrong").status_code == 422
        response = load(http, blob)
        assert response.status_code == 200, response.text
        data = response.json()
        assert pid != data["pid"] and data["status"] == "draft"
        out = build(store, data["pid"])
        if not cad:
            assert (out / "assets" / p.shots[0].asset).read_bytes() == png()
        else:
            assert (out / "model.step").is_file()
        assert store.read(pid)[0] == 1


def test_relink_drawing(lab):
    store, http = lab
    picture = proxy(png())
    p = sample("flange")
    p.reference = sha(picture) + ".png"
    from frametrace.projects import Pin

    p.pins = {"thickness": Pin(x=0.2, y=0.3, value=16)}
    pid = store.create(p)
    assets = store.root / pid / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    (assets / p.reference).write_bytes(picture)
    new = load(http, (build(store, pid) / "bundle.zip").read_bytes()).json()
    url = f"{API}/{new['pid']}/1"
    assert http.get(url).json()["relink"]
    assert (
        http.post(url + "/relink", files={"file": ("x.png", png("blue"))}).status_code
        == 422
    )
    restored = http.post(url + "/relink", files={"file": ("x.png", png())}).json()
    assert restored["v"] == 2 and restored["data"]["pins"]["thickness"]["value"] == 16
    assert (store.root / new["pid"] / "assets" / p.reference).read_bytes() == picture


def issue(http, url, **changes):
    return http.post(
        url + "/issues",
        json=dict(
            {"level": "blocker", "text": "复查", "target": "S02", "frame": 0}, **changes
        ),
    )


def test_issue_anchors(lab):
    store, http = lab
    url, root = movie(store)
    second = json.loads((root / "quality.json").read_text())["shots"][1]
    assert (
        issue(http, url, frame=second["end_frame"] - second["start_frame"]).status_code
        == 422
    )
    assert issue(http, url).is_success
    assert http.get(url).json()["issues"][0]["absolute"] == second["start_frame"]
    pid = store.create(sample("panel"))
    build(store, pid)
    url = f"{API}/{pid}/1"
    assert issue(http, url, target="thickness").is_success
    assert http.get(url).json()["issues"][0]["value"] == 6
    assert issue(http, url, target="kind").status_code == 422


def test_issue_lifecycle(lab):
    store, http = lab
    url, _ = movie(store)
    assert issue(http, url).is_success
    first = http.get(url).json()["issues"][0]
    route = url + "/issues/" + str(first["id"])
    close = {"action": "close", "previous": first["latest"], "note": "已核"}
    assert http.post(route, json=close).is_success
    assert http.post(route, json=close).status_code == 422
    status = http.get(url).json()
    assert not status["block"]
    assert http.post(
        route, json={**close, "action": "reopen", "previous": status["sequence"]}
    ).is_success
    status = http.get(url).json()
    assert status["block"] and len(status["issues"][0]["changes"]) == 2


def approve(http, url, **changes):
    state = http.get(url).json()
    review = dict(
        media=True,
        technical=True,
        rights=True,
        until=date.today().isoformat(),
        audience="演示",
        reviewer="核对人",
        sequence=state["sequence"],
        artifact=state["artifact"],
    )
    return http.post(url + "/review", json={**review, **changes})


def test_review_gate(lab):
    store, http = lab
    url, _ = movie(store)
    assert approve(http, url, until="2001-01-01").status_code == 422
    assert approve(http, url, rights=False).status_code == 422
    assert approve(http, url).is_success
    review = http.get(url).json()["review"]
    assert http.post(url + f"/review/{review['id']}/revoke").is_success
    assert not http.get(url).json()["review"]
    assert approve(http, url).is_success
    assert issue(http, url).is_success
    assert not http.get(url).json()["review"]
    assert approve(http, url).status_code == 422


def test_display_copy(lab):
    store, http = lab
    url, root = movie(store)
    assert approve(http, url).is_success
    rid = http.get(url).json()["review"]["id"]
    before = http.get(url + "/preview")
    body = {"review_id": rid, "checked_pixels": True, "image": sha(before.content)}
    assert (
        http.post(url + "/preview", json={**body, "image": "0" * 64}).status_code == 422
    )
    after = http.post(url + "/preview", json=body)
    assert before.content == after.content
    with Image.open(BytesIO(after.content)) as image:
        assert image.mode == "RGB" and not image.info and image.format == "PNG"
    (root / "poster.jpg").write_bytes(b"invalid")
    assert http.post(url + "/preview", json=body).status_code == 422


def test_offline_course(lab):
    store, http = lab
    url, root = movie(store)
    response = http.get(url + "/course.zip")
    assert response.is_success, response.text[:200]
    with ZipFile(BytesIO(response.content)) as z:
        doc = z.read("index.html").decode()
        report = json.loads((root / "quality.json").read_text())
        assert f"{report['shots'][1]['start_frame'] / report['fps']:.9f}" in doc
        assert "&lt;script&gt;" in doc
        assert z.read("captions.vtt").startswith(b"WEBVTT")
        assert z.read("movie.mp4") == (root / "movie.mp4").read_bytes()
    (root / "captions.srt").unlink()
    assert http.get(url + "/course.zip").status_code == 422


def test_quiz_audiences(lab):
    store, http = lab
    url, _ = movie(store)
    question = {"shot": "S02", "prompt": "温度？", "answer": "only_answer"}
    assert http.post(url + "/questions", json=question).is_success
    assert (
        http.post(url + "/questions", json={**question, "shot": "S09"}).status_code
        == 422
    )
    student = http.get(url + "/worksheet/student").text
    teacher = http.get(url + "/worksheet/teacher").text
    for clue in ["only_answer", "原文 P1"]:
        assert clue in teacher and clue not in student
    assert "温度" in student
    ident = http.get(url).json()["questions"][0]["id"]
    assert http.post(url + f"/questions/{ident}/remove").is_success
    assert http.get(url + "/worksheet/student").status_code == 422


def test_receipt_scope(lab):
    store, http = lab
    url, root = movie(store)
    assert http.post(
        url + "/questions",
        json={"shot": "S01", "prompt": "问题", "answer": "sensitive"},
    ).is_success
    assert issue(http, url).is_success
    issue_info = http.get(url).json()["issues"][0]
    assert http.post(
        url + "/issues/" + str(issue_info["id"]),
        json={"previous": issue_info["latest"], "action": "close", "note": "已复核"},
    ).is_success
    assert approve(http, url).is_success
    report = http.get(url).json()
    image = http.get(url + "/preview").content
    assert http.post(
        url + "/preview",
        json={
            "checked_pixels": True,
            "image": sha(image),
            "review_id": report["review"]["id"],
        },
    ).is_success
    entry = http.get(url + "/receipt.json").json()
    assert entry["local_review"]
    assert [e["type"] for e in entry["events"]][-4:] == [
        "issue",
        "close",
        "review",
        "display",
    ]
    assert entry["artifact_sha256"] == sha((root / "movie.mp4").read_bytes())
    assert any(a["type"] == "issue" for a in entry["events"])
    assert not entry["customer_approved"] and "sensitive" not in str(entry)
    other, _ = movie(store)
    assert http.get(other + "/receipt.json").json()["events"] == []
    (root / "movie.mp4").write_bytes(b"broken")
    assert http.get(url + "/receipt.json").status_code == 422


def test_offline_verifier(lab, tmp_path):
    store, http = lab
    url, _ = movie(store)
    response = http.get(url + "/course.zip")
    tool = tmp_path / "verify.py"
    tool.write_bytes(http.get(API + "/verifier.py").content)
    course = tmp_path / "course"
    with ZipFile(BytesIO(response.content)) as z:
        z.extractall(course)

    def call(key=response.headers["X-Manifest-SHA256"]):
        return subprocess.run(
            [sys.executable, "-I", str(tool), str(course), key],
            capture_output=True,
            text=True,
        )

    assert call().returncode == 0
    assert call("0" * 64).returncode == 1
    (course / "captions.vtt").unlink()
    (course / "movie.mp4").write_bytes(b"broken")
    result = call()
    assert (
        result.returncode == 1 and "缺失" in result.stdout and "已改变" in result.stdout
    )


def test_rights_change_invalidates_review(lab):
    from frametrace.desk import record

    store, http = lab
    pid = store.create(sample("panel"))
    build(store, pid)
    url = f"{API}/{pid}/1"
    assert approve(http, url).is_success
    for right in ("仅内部", "允许展示"):
        with store.tx() as db:
            record(
                db,
                pid,
                1,
                "evidence",
                dict(v=1, object="项目", source="图纸", category="现场", rights=right),
            )
        assert http.get(url).json()["review"] is None
        assert approve(http, url).is_success == (right == "允许展示")
