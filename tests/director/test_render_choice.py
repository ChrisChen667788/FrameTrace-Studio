"""Exercise asset adoption through FFmpeg, without any remote provider."""

import asyncio
import hashlib
import sqlite3

from frametrace.app import create_app
from frametrace.director import art_bytes
from tests.art_review.test_scene import grades, scene, submissions
from tools.director_reopen import LocalAPI, frame_hashes, lesson


def test_selected_image_invalidates_only_second_shot(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    monkeypatch.delenv("FT_ART_CONFIG", raising=False)
    asyncio.run(exercise(tmp_path))


async def exercise(root):
    app = create_app(root)
    client = LocalAPI(app)
    async with app.router.lifespan_context(app):
        examples = await client.call("GET", "/api/projects")
        assert len(examples) == 3
        for item in examples:
            assert (await client.call("GET", "/api/p/" + item["pid"]))[
                "status"
            ] == "draft"
        pid = (await client.call("POST", "/api/new", lesson()))["pid"]
        prefix = f"/api/director/{pid}/1/"
        await client.build(pid, 1)
        orig = await client.files(pid, 1)
        art = await client.call(
            "POST", prefix + "analyze", {**scene(), "images": submissions()}
        )
        batch = art["batch"]
        decision = await client.call(
            "POST", prefix + "select", {"batch": batch, "ratings": grades()}
        )
        assert decision["winner"] == "C"
        png = await client.call("GET", prefix + "selected/" + batch, as_bytes=True)
        await client.call("POST", prefix + "apply", {"batch": batch, "shot": "S02"})
        view = await client.build(pid, 2)
        assert (
            view["data"]["shots"][1]["asset"]
            == hashlib.sha256(png).hexdigest() + ".png"
        )
        after = await client.files(pid, 2)
        assert after["S01.mp4"] == orig["S01.mp4"]
        assert after["S02.mp4"] != orig["S02.mp4"]
        assert frame_hashes(after["movie.mp4"]) != frame_hashes(orig["movie.mp4"])
        assert after["captions.srt"] == orig["captions.srt"]
        assert after["captions.vtt"] == orig["captions.vtt"]
        with sqlite3.connect(root / "workspace.sqlite") as db:
            db.execute(
                "insert into rights_log (sha,scope,pid) values(?,?,?)",
                (
                    hashlib.sha256(art_bytes(scene()["reference"])).hexdigest(),
                    "撤回",
                    pid,
                ),
            )
        await client.call("GET", f"/api/files/{pid}/2/movie.mp4", expected=403)
        assert (
            await client.call("GET", f"/api/files/{pid}/1/movie.mp4", as_bytes=True)
        ) == orig["movie.mp4"]
