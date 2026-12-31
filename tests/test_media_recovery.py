"""Recheck real encoded media and exported scripts without any remote service."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageFont

from frametrace import media, package
from tests.test_media import film


def one_shot():
    p = film()
    p["shots"] = [p["shots"][0]]
    return p


def test_same_path_font_replacement_matches_cold_render(tmp_path, monkeypatch):
    # Keep the control outside this process's Python and FreeType caches.
    local = tmp_path / "type.ttf"
    source = Path(media._fonts()[0][0])
    local.write_bytes(ImageFont.load_default().font_bytes)
    monkeypatch.setenv("FRAMETRACE_FONT", str(local))
    project = one_shot()
    first = media.render(project, tmp_path / "first", tmp_path / "cache")
    assert first["font_hashes"][0][0] == media._hash(local)
    shutil.copyfile(source, tmp_path / "next.ttf")
    (tmp_path / "next.ttf").replace(local)
    second = media.render(project, tmp_path / "second", tmp_path / "cache")
    assert second["font_hashes"][0][0] == media._hash(local)
    code = """
import sys,json,importlib.util
from pathlib import Path
spec=importlib.util.spec_from_file_location("cold",sys.argv[1])
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
m.render(json.loads(sys.argv[2]), Path('cold'), Path('empty_cache'))
"""
    subprocess.run(
        [sys.executable, "-B", "-c", code, media.__file__, json.dumps(project)],
        cwd=tmp_path,
        check=True,
        timeout=90,
    )
    assert (tmp_path / "second/poster.jpg").read_bytes() == (
        tmp_path / "cold/poster.jpg"
    ).read_bytes()
    assert second["sha256"] == media._hash(tmp_path / "cold/movie.mp4")
    assert first["sha256"] != second["sha256"]


def test_repaired_mux_is_not_reported_as_reused(tmp_path, monkeypatch):
    p = one_shot()
    p["voice"] = True
    monkeypatch.setattr(media.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(media.shutil, "which", lambda cmd: "say")
    monkeypatch.setattr(media, "_speak", lambda *args: b"\x01\x02" * media.RATE)
    cache = tmp_path / "cache"
    initial = media.render(p, tmp_path / "a", cache)
    assert initial["audio"] is True
    image = initial["shots"][0]["picture_key"]
    (mux,) = [m for m in cache.glob("*.mp4") if m.stem != image]
    mux.write_bytes(b"incomplete")
    rebuilt = media.render(p, tmp_path / "b", cache)
    assert rebuilt["shots"][0]["picture_cached"] and rebuilt["shots"][0]["audio_cached"]
    assert rebuilt["rendered"] == ["S01"] and rebuilt["reused"] == []
    assert media._valid(mux) and media._hash(mux) == initial["shots"][0]["sha256"]
    assert media.render(p, tmp_path / "c", cache)["reused"] == ["S01"]


def test_exported_film_checks_original_asset_before_render(tmp_path):
    target = tmp_path / "frametrace"
    target.mkdir()
    (target / "__init__.py").touch()
    shutil.copyfile(media.__file__, target / "media.py")
    (tmp_path / "rebuild.py").write_text(
        package.SCRIPT.replace("BUILD_MODULE", "media")
    )
    assets = tmp_path / "assets"
    assets.mkdir()
    path = assets / "preview.png"
    Image.new("RGB", (50, 40), "red").save(path)
    authorized = path.with_name(media._hash(path) + ".png")
    path.rename(authorized)
    project = one_shot()
    project["kind"] = "film"

    def rebuild():
        (tmp_path / "project.json").write_text(json.dumps(project))
        return subprocess.run(
            [sys.executable, "-E", "-s", "-B", "rebuild.py", "S01"],
            cwd=tmp_path,
            capture_output=True,
            check=False,
            timeout=90,
        )

    original = authorized.read_bytes()
    project["shots"][0]["asset"] = authorized.name
    Image.new("RGB", (50, 40), "blue").save(authorized)
    assert rebuild().returncode and not (tmp_path / "rebuilt").exists()
    authorized.write_bytes(original)
    project["shots"][0]["background"] = str(authorized)
    assert rebuild().returncode and not (tmp_path / "rebuilt").exists()
    project["shots"][0].pop("background")
    assert rebuild().returncode == 0
    report = json.loads((tmp_path / "rebuilt/quality.json").read_text())
    assert report["shots"][0]["background_sha256"] == media._hash(authorized)
