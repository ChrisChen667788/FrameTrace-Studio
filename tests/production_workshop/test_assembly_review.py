import json

import pytest

from tools import assembly_review as app


@pytest.mark.parametrize(
    "name",
    [
        "../asset",
        "nested/clip",
        "/tmp/source",
        ".hidden",
        "a'b",
        "a\nb",
        "a:b",
        "a%20b",
        "link",
    ],
)
def test_review_rejects_unsafe_directory(tmp_path, name):
    (tmp_path / "link").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        app.child(tmp_path, name)


def test_review_accepts_only_verified_motion(tmp_path, monkeypatch):
    folder = tmp_path / "demo"
    folder.mkdir()
    page = tmp_path / "review.html"

    def result(root, reference):
        assert root == folder and reference is None
        return {
            "scene_sha256": "sha",
            "video": {"frames": 96, "max_rgb_mae": 1},
            "rotors": [{"measured_rpm": 3, "parts": 1}],
            "contact_samples": 191,
        }

    monkeypatch.setattr(app, "verify", result)
    doc = {
        "settings": {
            "motion": False,
            "reference": False,
            "kind": "mill",
            "width": 1920,
            "film_samples": 4,
        },
        "motion": [{"lens": 51}] * 96,
        "environment_objects": 42,
        "surfaces": ["a"],
        "frames": 96,
    }
    bad = "</script><script>throw Error()</script>"
    (folder / "direction.json").write_text(json.dumps({"intent": bad, "lights": []}))
    file = folder / "assembly.json"
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        app.review(page, ["demo"])
    assert not page.exists()
    doc["settings"]["motion"] = True
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        app.review(page, ["demo", "demo"])
    with pytest.raises(ValueError):
        app.review(page, ["demo"], [("other", "original")])
    assert len(app.review(page, ["demo"])) == 64
    html = page.read_text()
    assert (
        "__ASSEMBLY_DATA__" not in html
        and bad not in html
        and r"\u003c/script>" in html
    )
    with pytest.raises(ValueError):
        app.review(page, ["demo"])
