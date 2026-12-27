"""In-process HTTP regression tests, with one single-worker temporary studio.

No server listens on a TCP port. The bundled programs are rebuilt in fresh
directories, without the checkout on PYTHONPATH or its existing render cache.
"""

import json
import subprocess
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from fastapi.testclient import TestClient
from frametrace.app import create_app
from PIL import Image

WRITE = {"X-FrameTrace": "local"}


def png():
    buf = BytesIO()
    Image.new("RGB", (128, 72), "#38939e").save(buf, "PNG")
    return {"file": ("preview.png", buf.getvalue(), "image/png")}


class TestLocalAPI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = TemporaryDirectory(prefix="frametrace-api-")
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.http = cls.enterClassContext(TestClient(create_app(cls.root / "studio")))
        # The initial projects are rendered once by the real single-worker queue.
        cls.initial = cls.http.get("/api/projects").json()

    def ok(self, response):
        self.assertEqual(response.status_code, 200, response.text[:500])
        return response.json()

    def post(self, url, **kwargs):
        return self.http.post(url, headers=WRITE, **kwargs)

    def new(self, kind, **fields):
        return self.ok(self.post("/api/new", data={"kind": kind, **fields}))

    def put(self, pid, version, data):
        return self.http.put(f"/api/p/{pid}/{version}", json=data, headers=WRITE)

    def view(self, pid):
        return self.ok(self.http.get(f"/api/p/{pid}"))

    def ready(self, pid, version):
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            state = self.view(pid)
            self.assertEqual(state["v"], version)
            if state["status"] == "ready":
                return state
            self.assertIn(state["status"], ("queued", "running"), state.get("error"))
            time.sleep(0.25)
        self.fail(f"Timed out waiting for {pid} R{version}")

    def file(self, pid, version, name):
        response = self.http.get(f"/api/files/{pid}/{version}/{name}")
        self.assertEqual(response.status_code, 200, name)
        self.assertTrue(response.content)
        return response.content

    def rebuild(self, pid, version):
        """Inspect and re-run only the locally generated test archive."""
        folder = self.root / f"independent {pid}-{version}"
        with ZipFile(BytesIO(self.file(pid, version, "bundle.zip"))) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            self.assertEqual(len(names), len(set(names)))
            hashes = json.loads(archive.read("sha256.json"))
            self.assertEqual(set(names), set(hashes) | {"sha256.json"})
            for name, digest in hashes.items():
                path = PurePosixPath(name)
                self.assertFalse(path.is_absolute())
                self.assertFalse(
                    set(path.parts) & {"..", ".cache", "state", "__pycache__"}
                )
                self.assertEqual(digest, sha256(archive.read(name)).hexdigest(), name)
            archive.extractall(folder)
        self.assertEqual(
            (folder / "project.json").read_bytes(),
            self.file(pid, version, "project.json"),
        )
        self.assertFalse((folder / "rebuilt").exists())
        # -E ignores PYTHONPATH; -s disables user site packages. Only the
        # extracted package and dependencies from this interpreter are used.
        run = subprocess.run(
            [sys.executable, "-E", "-s", "-B", "rebuild.py"],
            cwd=folder,
            capture_output=True,
            timeout=240,
            check=False,
        )
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace")[-1400:])
        return folder

    def test_local_boundary_and_input_limits(self):
        client = self.http
        path = "/api/projects"
        response = client.get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn(
            "frame-ancestors 'none'", response.headers["Content-Security-Policy"]
        )
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual(
            client.get(path, headers={"host": "remote.invalid"}).status_code, 400
        )
        self.assertEqual(
            client.get(path, headers={"sec-fetch-site": "cross-site"}).status_code, 403
        )
        before = response.json()
        self.assertEqual(
            client.post("/api/new", data={"kind": "heat"}).status_code, 403
        )
        self.assertEqual(
            client.post(
                "/api/new", headers={**WRITE, "content-length": str(43 * 1024**2)}
            ).status_code,
            413,
        )
        for data in (
            {"kind": "film", "text": " "},
            {"kind": "film", "text": "一镜。" * 25},
            {"kind": "unknown"},
        ):
            with self.subTest(data=data):
                self.assertEqual(self.post("/api/new", data=data).status_code, 422)
        for blob in (b"\xff", b"%PDF broken"):
            response = self.post(
                "/api/new", data={"kind": "film"}, files={"file": ("input", blob)}
            )
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.ok(client.get(path)), before)
        self.assertEqual(client.get("/api/p/missing").status_code, 404)

    def test_text_anchors_locks_and_restore(self):
        original = self.new(
            "film", title="现场讲解", text="导入原文。\n检查参数 20 kW。"
        )
        pid, data = original["pid"], original["data"]
        self.assertEqual(original["status"], "draft")
        self.assertEqual([s["id"] for s in data["shots"]], ["S01", "S02"])
        self.assertIn("行 2", data["shots"][1]["source"])
        self.assertEqual(self.view(pid), original)
        self.assertEqual(self.ok(self.put(pid, 1, data))["v"], 1)
        self.assertEqual(
            self.http.get(f"/api/files/{pid}/1/bundle.zip").status_code, 404
        )
        for change in (
            {"quote": "替换原文"},
            {"source": "别的出处"},
            {"id": "S99"},
            {"background": "raw.png"},
        ):
            modified = deepcopy(data)
            modified["shots"][0].update(change)
            with self.subTest(change=change):
                self.assertEqual(self.put(pid, 1, modified).status_code, 422)
        locked = deepcopy(data)
        locked["shots"][0]["locked"] = True
        self.assertEqual(self.ok(self.put(pid, 1, locked))["v"], 2)
        for still_locked in [True, False]:
            invalid = deepcopy(locked)
            invalid["shots"][0].update(text="越过锁定", locked=still_locked)
            self.assertEqual(self.put(pid, 2, invalid).status_code, 422)
        self.assertEqual(self.put(pid, 1, data).status_code, 409)
        self.assertEqual(self.post(f"/api/p/{pid}/1/build").status_code, 409)
        self.assertEqual(self.ok(self.put(pid, 2, data))["v"], 3)
        edited = deepcopy(data)
        edited["shots"][1]["text"] = "检查参数 30 kW。"
        self.assertIn("30", " ".join(self.ok(self.put(pid, 3, edited))["flags"]))
        restored = self.ok(self.post(f"/api/p/{pid}/4/restore/1"))
        self.assertEqual(restored["data"], data)
        self.assertEqual([x["v"] for x in restored["history"]], [5, 4, 3, 2, 1])
        self.assertFalse(restored["flags"])

    def test_two_windows_cannot_overwrite_each_other(self):
        initial = self.new("film", text="保存一次。")
        pid = initial["pid"]

        def save(title):
            return self.put(pid, 1, dict(initial["data"], title=title))

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(save, ["甲窗口", "乙窗口"]))
        self.assertEqual(sorted(r.status_code for r in responses), [200, 409])
        winner = next(r.json() for r in responses if r.status_code == 200)
        self.assertEqual(self.view(pid)["data"], winner["data"])
        self.assertEqual(winner["v"], 2)

    def test_b03_incremental_render_and_independent_rebuild(self):
        self.assertEqual(len(self.initial), 3)
        pid = next(p["pid"] for p in self.initial if p["kind"] == "film")
        v1 = self.ready(pid, 1)
        report = v1["report"]
        self.assertEqual(v1["data"]["heat"], 1)
        self.assertEqual(report["rendered"], ["S01", "S02", "S03", "S04"])
        self.assertEqual(report["frames"], report["checks"]["verified_pts"])
        self.assertFalse(report["release_approved"])
        self.assertFalse(report["source_warnings"])
        self.assertEqual(
            self.http.get(f"/api/files/{pid}/1/rebuild.py").status_code, 404
        )
        first_hash = sha256(self.file(pid, 1, "movie.mp4")).hexdigest()
        self.assertEqual(first_hash, report["sha256"])
        self.assertEqual(self.post(f"/api/p/{pid}/1/heat/3").status_code, 422)
        v2 = self.ok(self.post(f"/api/p/{pid}/1/heat/2"))
        self.assertEqual(v2["v"], 2)
        self.assertEqual(v2["status"], "draft")
        self.assertIn("40 °C", v2["data"]["shots"][3]["text"])
        for _ in range(2):
            self.ok(self.post(f"/api/p/{pid}/2/build"))
        result = self.ready(pid, 2)["report"]
        self.assertEqual(result["rendered"], ["S03", "S04"])
        self.assertEqual(result["reused"], ["S01", "S02"])
        self.assertEqual(json.loads(self.file(pid, 2, "quality.json")), result)
        self.assertEqual(sha256(self.file(pid, 1, "movie.mp4")).hexdigest(), first_hash)
        self.assertNotEqual(result["sha256"], first_hash)
        for shot in result["shots"]:
            encoded = self.file(pid, 2, shot["id"] + ".mp4")
            self.assertEqual(sha256(encoded).hexdigest(), shot["sha256"])
        self.assertIn(
            v2["data"]["shots"][2]["quote"], self.file(pid, 2, "script.md").decode()
        )
        folder = self.rebuild(pid, 2)
        rebuilt = folder / "rebuilt"
        fresh = json.loads((rebuilt / "quality.json").read_text())
        self.assertEqual(
            fresh["renderer_sha256"],
            sha256((folder / "frametrace/media.py").read_bytes()).hexdigest(),
        )
        self.assertEqual(
            fresh["sha256"], sha256((rebuilt / "movie.mp4").read_bytes()).hexdigest()
        )
        self.assertEqual(fresh["frames"], fresh["checks"]["verified_pts"])
        self.assertEqual(fresh["audio_status"], result["audio_status"])
        self.assertEqual(fresh["rendered"], ["S01", "S02", "S03", "S04"])
        self.assertFalse(fresh["reused"])
        self.assertFalse(fresh["checks"]["black_samples"])

    def test_assets_are_project_local(self):
        project = self.new("film", text="测试插片。")
        pid = project["pid"]
        path = f"/api/p/{pid}/asset"
        invalid = self.post(
            path, files={"file": ("fake.png", b"not an image", "image/png")}
        )
        self.assertEqual(invalid.status_code, 422)
        key = self.ok(self.post(path, files=png()))["key"]
        self.assertRegex(key, r"^[a-f0-9]{64}\.png$")
        self.assertEqual(self.ok(self.post(path, files=png()))["key"], key)
        other = self.new("film", text="另一个工程。")
        other["data"]["shots"][0]["asset"] = key
        self.assertEqual(self.put(other["pid"], 1, other["data"]).status_code, 422)

        data = deepcopy(project["data"])
        data["voice"] = False
        data["shots"][0]["asset"] = key
        saved = self.ok(self.put(pid, 1, data))
        self.assertEqual(saved["v"], 2)
        self.ok(self.post(f"/api/p/{pid}/2/build"))
        result = self.ready(pid, 2)["report"]
        self.assertEqual(result["shots"][0]["panel"], "media")
        self.assertEqual(result["shots"][0]["background_sha256"], key.split(".")[0])
        self.assertFalse(result["audio"])
        with ZipFile(BytesIO(self.file(pid, 2, "bundle.zip"))) as bundle:
            self.assertEqual(
                sha256(bundle.read("assets/" + key)).hexdigest(), key.split(".")[0]
            )
            self.assertNotIn(str(self.root), bundle.read("project.json").decode())
        rebuilt = self.rebuild(pid, 2) / "rebuilt"
        receipt = json.loads((rebuilt / "quality.json").read_text())
        self.assertEqual(receipt["shots"][0]["background_sha256"], key.split(".")[0])
        self.assertEqual(receipt["sha256"], result["sha256"])
        sample = self.file(pid, 2, "movie.mp4")
        movie = self.ok(
            self.post(path, files={"file": ("demo.mp4", sample, "video/mp4")})
        )
        self.assertRegex(movie["key"], r"^[a-f0-9]{64}\.mp4$")

    def test_cad_drawings_export_rebuild_and_explain(self):
        # Consume a ready 3D deliverable, then create a new project from its drawing.
        flange = next(
            p
            for p in self.initial
            if p["kind"] == "cad"
            and self.view(p["pid"])["data"]["params"]["kind"] == "flange"
        )
        source = self.ready(flange["pid"], 1)
        svg = self.file(flange["pid"], 1, "drawing.svg")
        drawing = self.ok(
            self.post(
                "/api/new",
                data={"kind": "drawing"},
                files={"file": ("flange.svg", svg, "image/svg+xml")},
            )
        )
        self.assertEqual(drawing["data"]["params"], source["data"]["params"])
        pid = drawing["pid"]
        self.assertEqual(
            self.post(f"/api/p/{pid}/1/explain", files=png()).status_code, 422
        )
        geometry = deepcopy(drawing["data"])
        geometry["params"]["unit"] = "cm"
        self.assertEqual(self.put(pid, 1, geometry).status_code, 422)
        geometry["params"].update(unit="mm", thickness=12)
        self.assertEqual(self.ok(self.put(pid, 1, geometry))["v"], 2)
        self.ok(self.post(f"/api/p/{pid}/2/build"))
        result = self.ready(pid, 2)["report"]
        self.assertTrue(result["passed"])
        self.assertFalse(result["manufacturing_approved"])
        self.assertEqual(result["hole_count"], 8)
        self.assertAlmostEqual(result["dimensions_mm"][2], 12, delta=1e-5)
        self.assertEqual(json.loads(self.file(pid, 2, "inspection.json")), result)
        self.assertEqual(self.file(pid, 2, "model.glb")[:4], b"glTF")
        self.assertIn(b"ISO-10303-21", self.file(pid, 2, "model.step")[:100])
        folder = self.rebuild(pid, 2)
        rebuilt = json.loads((folder / "rebuilt/inspection.json").read_text())
        self.assertTrue(rebuilt["passed"])
        self.assertEqual(rebuilt["dimensions_mm"], result["dimensions_mm"])
        self.assertEqual(rebuilt["hole_count"], result["hole_count"])
        self.assertEqual(
            self.post(f"/api/p/{pid}/1/explain", files=png()).status_code, 409
        )
        before = self.ok(self.http.get("/api/projects"))
        bad_image = {"file": ("invalid.png", b"invalid data", "image/png")}
        self.assertEqual(
            self.post(f"/api/p/{pid}/2/explain", files=bad_image).status_code, 422
        )
        self.assertEqual(self.ok(self.http.get("/api/projects")), before)
        film = self.ok(self.post(f"/api/p/{pid}/2/explain", files=png()))
        self.assertNotEqual(film["pid"], pid)
        self.assertEqual(film["data"]["kind"], "film")
        shot = film["data"]["shots"][0]
        self.assertIn("12", shot["narration"])
        self.assertIn("8", shot["narration"])
        self.assertIn(pid[:8], shot["source"])
        self.assertIn("R2", shot["source"])
        self.assertTrue(shot["asset"].endswith(".png"))
        self.ok(self.post(f"/api/p/{film['pid']}/{film['v']}/build"))
        movie = self.ready(film["pid"], film["v"])["report"]
        self.assertEqual(
            movie["shots"][0]["background_sha256"], shot["asset"].split(".")[0]
        )
        self.assertFalse(movie["release_approved"])
        self.assertEqual(self.view(pid)["v"], 2)

    def test_reference_pins_follow_dimensions_and_exclude_proxy(self):
        a = self.new("flange")
        pid, data = a["pid"], a["data"]
        k = self.ok(self.post(f"/api/p/{pid}/asset", files=png()))["key"]
        self.assertEqual(self.http.get(f"/api/p/{pid}/ref/{k}").status_code, 200)
        data.update(
            reference=k, pins={"thickness": {"x": 0.41, "y": 0.61, "value": 16}}
        )
        first = self.ok(self.put(pid, 1, data))
        self.assertEqual(len(first["flags"]), 5)
        self.ok(self.post(f"/api/p/{pid}/2/build"))
        self.ready(pid, 2)
        with ZipFile(BytesIO(self.file(pid, 2, "bundle.zip"))) as z:
            self.assertFalse(any(x.endswith(".png") for x in z.namelist()))
            self.assertFalse(json.loads(z.read("source-review.json"))["approved"])
        self.assertEqual(
            self.post(f"/api/p/{pid}/2/explain", files=png()).status_code, 422
        )
        data["params"]["thickness"] = 17
        self.assertEqual(self.put(pid, 2, data).status_code, 422)
        data["pins"] = {}
        self.assertEqual(len(self.ok(self.put(pid, 2, data))["flags"]), 6)


if __name__ == "__main__":
    unittest.main()
