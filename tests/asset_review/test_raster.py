"""Operation 27. Controlled pixel planes, never evidence of a real camera sign-off."""

import base64
import hashlib
import io
from functools import lru_cache

import pytest
from PIL import Image

from frametrace.asset_review import examples, run
from frametrace.review_lab import group


@lru_cache
def layer(default, bits=16, changed=None):
    im = Image.new("L" if bits == 8 else "I;16", (1920, 1080), default)
    if changed is not None:
        im.putpixel((961, 539), changed)
    f = io.BytesIO()
    im.save(f, format="PNG")
    data = f.getvalue()
    return {
        "sha256": hashlib.sha256(data).hexdigest(),
        "png": base64.b64encode(data).decode(),
    }


def example():
    d = examples()[27]
    d["raster"] = {
        "parts": {"rotor": 7},
        "focus_marker": "M0",
        "views": [
            {
                "name": cam["name"],
                "frame": cam["frame"],
                "revision": "R1",
                "focus_m": 1,
                "unit_m": 1,
                "object_id": layer(7),
                "z_mm": layer(1000),
                "specular": layer(0, 8),
            }
            for cam in d["cameras"]
        ],
    }
    return d


def test_eight_cameras():
    d = example()
    report = group(27).run(27, d)
    assert report["state"] == "review" and len(report["ue"]["rail"]) == 8
    assert (
        len(report["raster"]["focus"]) == 8 and len(report["raster"]["samples"]) == 24
    )
    assert all(r["counts"]["clear"] == 25 for r in report["raster"]["samples"])


@pytest.mark.parametrize(
    "key,plane,cause",
    [
        ("object_id", layer(7, 16, 19), "wrong_part"),
        ("z_mm", layer(1000, 16, 940), "foreground"),
        ("z_mm", layer(1000, 16, 1030), "behind"),
        ("z_mm", layer(1000, 16, 0), "no_hit"),
        ("specular", layer(0, 8, 192), "glare"),
    ],
)
def test_partial_pixel_issues(key, plane, cause):
    d = example()
    d["raster"]["views"][0][key] = plane
    report = run(27, d)
    assert report["state"] == "blocked" and not report["ue"]["rail"]
    marker = report["raster"]["samples"][0]
    assert marker["counts"]["clear"] == 24 and marker["counts"][cause] == 1
    assert len(report["raster"]["issues"]) == 1


@pytest.mark.parametrize(
    "bad",
    ["digest", "time", "wrong_depth", "revision", "bad_object", "missing", "duplicate"],
)
def test_raster_binding(bad):
    d = example()
    views = d["raster"]["views"]
    if bad == "digest":
        views[0]["specular"] = layer(0, 8) | {"sha256": "0" * 64}
    if bad == "time":
        views[0]["frame"] += 1
    if bad == "wrong_depth":
        views[0]["z_mm"] = layer(0, 8)
    if bad == "revision":
        views[0]["revision"] = "other"
    if bad == "bad_object":
        d["raster"]["parts"]["rotor"] = True
    if bad == "missing":
        views.pop()
    if bad == "duplicate":
        views[1] = views[0]
    with pytest.raises(ValueError):
        run(27, d)


def test_focus_and_event_gates():
    d = example()
    d["raster"]["views"][0]["focus_m"] = 1.021
    d["events"]["detail"][0]["part"] = "case"
    r = run(27, d)
    assert not r["ue"]["rail"] and len(r["issues"]) == 2
    assert r["raster"]["focus"][0]["delta_m"] == pytest.approx(0.021)


def test_missing_identity():
    d = example()
    for rows in d["events"].values():
        rows[0]["part"] = "unknown"
    assert run(27, d)["state"] == "blocked"


def test_file_adapter(tmp_path):
    import json

    from tools.check_camera_passes import evaluate

    d = example()
    for r in d["raster"]["views"]:
        for kind in ("object_id", "z_mm", "specular"):
            path = tmp_path / f"{r['name']}-{kind}.png"
            raw = base64.b64decode(r[kind]["png"])
            path.write_bytes(raw)
            r[kind] = {"sha256": r[kind]["sha256"]}
    file = tmp_path / "layers.json"
    file.write_text(json.dumps(d))
    assert evaluate(file)["state"] == "review"
    (tmp_path / "CAM2-z_mm.png").write_bytes(b"wrong")
    with pytest.raises(ValueError, match="摘要"):
        evaluate(file)
