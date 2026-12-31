"""Offline review packages expose only hashes and anonymous relative names."""

import hashlib

import pytest
from PIL import Image

from tools.review_scene_trials import build


@pytest.fixture
def group(tmp_path):
    for idx, letter in enumerate("ABC"):
        folder = tmp_path / letter
        folder.mkdir()
        Image.new("RGB", (32, 18), (10 + idx, 32, 82)).save(folder / "hero.png")
    return tmp_path


def test_review_keeps_identities_private_and_does_not_rate(group):
    (group / "A" / "model.txt").write_text("secret_provider_name")
    digest = hashlib.sha256((group / "C" / "hero.png").read_bytes()).hexdigest()
    page = build(group)
    html = page.read_text()
    assert page == group / "index.html"
    assert digest in html
    assert str(group) not in html and "secret_provider_name" not in html
    assert "https://" not in html and "http://" not in html
    assert not list(group.rglob("*.json"))
    with pytest.raises(FileExistsError):
        build(group)
    assert html == page.read_text()


def test_partial_video_is_not_comparable(group):
    (group / "A" / "film.mp4").write_bytes(b"stub")
    with pytest.raises(ValueError, match="全部"):
        build(group)
    assert not (group / "index.html").exists()


def test_no_symlinks(group):
    (group / "A" / "start.png").symlink_to(group / "A" / "hero.png")
    with pytest.raises(ValueError, match="链接"):
        build(group)


def test_invalid_source(group):
    (group / "C" / "hero.png").write_bytes(b"bad image")
    with pytest.raises(OSError):
        build(group)
    assert not (group / "index.html").exists()


def test_no_singleton(tmp_path):
    (tmp_path / "A").mkdir()
    with pytest.raises(ValueError, match="至少"):
        build(tmp_path)


def test_packaging_scrubs_blender_path_and_checks_inputs(tmp_path):
    import json

    from PIL.PngImagePlugin import PngInfo

    from tools.review_scene_trials import package

    candidates = [tmp_path / "director-one", tmp_path / "director-two"]
    for i, p in enumerate(candidates):
        p.mkdir()
        meta = PngInfo()
        meta.add_text("File", "/private/user-id/scene.blend")
        q = {
            "step": 401,
            "hashes": {"part.step": "same"},
            "settings": {"width": 32, "samples": 32, "device": "CPU"},
            "stills": {},
        }
        for k in ["hero", "start", "end"]:
            f = p / (k + ".png")
            Image.new("RGB", (32, 18), (i + 52, 80, 100)).save(f, pnginfo=meta)
            q["stills"][k] = {"sha256": hashlib.sha256(f.read_bytes()).hexdigest()}
        (p / "quality.json").write_text(json.dumps(q))
    dest = tmp_path / "session"
    page = package(dest, candidates)
    mapping = json.loads((dest / "private-map.json").read_bytes())
    assert set(mapping) == {"A", "B"} and page.parent == dest / "review"
    for label, val in mapping.items():
        f = page.parent / label / "hero.png"
        assert (
            b"user-id" not in f.read_bytes() and val["folder"] not in page.read_text()
        )
        with Image.open(f) as x, Image.open(tmp_path / val["folder"] / "hero.png") as y:
            assert x.tobytes() == y.tobytes()
    with pytest.raises(ValueError):
        package(tmp_path / "dupe", [candidates[0]] * 2)
    q["step"] = 404
    (candidates[1] / "quality.json").write_text(json.dumps(q))
    with pytest.raises(ValueError, match="同题"):
        package(tmp_path / "mixed", candidates)
    (candidates[1] / "start.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="素材"):
        package(tmp_path / "broken", candidates)
