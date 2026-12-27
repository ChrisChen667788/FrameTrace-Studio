"""Synthetic, offline media fixtures only. No customer input or model charges."""

import base64
import hashlib
import json
import sqlite3
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from frametrace import art_review as art


def sample(n, *, edit=False, label="source", w=32, color=None):
    """Build a lossless technical fixture with a shared 8×8 upper-left patch."""
    image = Image.new("RGBA", (w, 32), color or (n, 3, 6, 255))
    if color is None:
        image.paste((2 if edit else 1, 2, 3, 255), (0, 0, 8, 8))
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Owner", label)
    output = BytesIO()
    image.save(output, format="PNG", pnginfo=metadata)
    return "data:image/png;base64," + base64.b64encode(output.getvalue()).decode(
        "ascii"
    )


def scene():
    return {
        "prompt": "设备沿厂房中轴排列",
        "camera": "正面 50mm",
        "constraints": "保留左上角仪表",
        "width": 32,
        "height": 32,
        "protected": [[0, 0, 8, 8]],
        "reference": sample(1),
    }


def submissions():
    return {
        "codex": sample(3, label="codex"),
        "seedream": sample(5, label="seedream"),
        "minimax": sample(7, label="minimax"),
    }


def grades(a=80, b=90, c=92):
    return {
        k: dict.fromkeys(["fidelity", "material", "light", "composition"], v)
        for k, v in zip("ABC", (a, b, c))
    }


def test_no_configuration_never_dispatches(tmp_path, monkeypatch):
    monkeypatch.delenv("FT_ART_CONFIG", raising=False)
    p = art.plan(tmp_path, scene())
    assert p["ready"] is False and p["maxCents"] is None
    assert [r["id"] for r in p["providers"]] == ["codex", "seedream", "minimax"]
    assert not list(tmp_path.iterdir())
    with pytest.raises(ValueError, match="三家"):
        art.dispatch(
            tmp_path, dict(scene(), planId=p["planId"], approved=True, maxCents=0)
        )
    assert art.latest(tmp_path) == {"last": None, "lastWinner": None}


def test_manual_blind_and_export(tmp_path):
    batch = art.analyze(tmp_path, dict(scene(), images=submissions()))
    assert batch["status"] == "review"
    assert all(p not in json.dumps(batch) for p in submissions())
    assert [row["id"] for row in batch["cards"]] == ["A", "B", "C"]
    assert art.get_review(tmp_path, batch["batch"]) == batch
    assert art.latest(tmp_path) == {"last": batch, "lastWinner": None}
    with pytest.raises(ValueError):
        art.selected_image(tmp_path, batch["batch"])
    for card in batch["cards"]:
        with Image.open(
            BytesIO(base64.b64decode(card["preview"].split(",")[1]))
        ) as img:
            assert "Owner" not in img.info
    ratings = grades()
    ratings["A"] = {"fidelity": 79, "material": 100, "light": 100, "composition": 100}
    ratings["B"]["light"] = 98
    vote = {"batch": batch["batch"], "ratings": ratings}
    result = art.select(tmp_path, vote)
    assert result["status"] == "winner" and result["winner"] == "C"
    assert result["ranking"][0]["score"] == 92
    assert result["ranking"][1]["score"] == 91.6
    assert result["ranking"][2]["eligible"] is False
    assert art.select(tmp_path, vote) == result
    assert art.latest(tmp_path)["lastWinner"]["decision"] == result
    expected = {"Codex Image": 3, "Seedream": 5, "MiniMax": 7}
    with Image.open(BytesIO(art.selected_image(tmp_path, batch["batch"]))) as chosen:
        assert (
            chosen.getpixel((10, 10))[0] == expected[result["ranking"][0]["provider"]]
        )
        assert chosen.format == "PNG" and "Owner" not in chosen.info
    with pytest.raises(ValueError, match="不能改分"):
        art.select(tmp_path, dict(vote, ratings=grades()))
    with pytest.raises(ValueError):
        art.get_review(tmp_path / "second", batch["batch"])
    art.analyze(tmp_path, dict(scene(), images={}))
    assert art.latest(tmp_path)["lastWinner"]["decision"] == result


@pytest.mark.parametrize(
    "bad,code",
    [
        (None, "缺少候选"),
        (sample(3, edit=True), "锁区"),
        (sample(2, w=31), "尺寸"),
        (sample(5, label="copied"), "重复"),
        (sample(1), "参考图"),
        (sample(3, color="black"), "色块"),
        (sample(3, color=(1, 1, 1, 0)), "透明"),
        (sample(8)[:-12], "解码"),
        (sample(2).replace("image/png", "image/jpeg"), "标识"),
        ("data:image/png;base64,A**A", "编码"),
        ("https://invalid.example/image.png", "图片内容"),
    ],
)
def test_technical_veto(tmp_path, bad, code):
    images = dict(submissions(), codex=bad)
    result = art.analyze(tmp_path, dict(scene(), images=images))
    assert result["status"] == "blocked"
    assert any(code in msg for msg in result["issues"])
    with pytest.raises(ValueError, match="技术检查"):
        art.select(tmp_path, {"batch": result["batch"], "ratings": grades()})


@pytest.mark.parametrize(
    "invalid",
    [
        {"width": True},
        {"width": 4096, "height": 4096},
        {"prompt": " "},
        {"camera": []},
        {"reference": None},
        {"protected": [[1, 10, 5, 33]]},
        {"protected": [[1, 10, 3, 10]]},
        {"protected": [[False, 0, 8, 8]]},
        {"url": "http://127.0.0.1/"},
        {"reference": sample(1, w=29)},
        {"reference": "file:///tmp/secret"},
    ],
)
def test_reject_invalid_plan(tmp_path, invalid):
    with pytest.raises(ValueError):
        art.plan(tmp_path, dict(scene(), **invalid))


@pytest.mark.parametrize("score", [True, None, 3.5, -1, 101, "95"])
def test_no_implied_votes(tmp_path, score):
    result = art.analyze(tmp_path, dict(scene(), images=submissions()))
    ratings = grades()
    ratings["C"]["light"] = score
    with pytest.raises(ValueError):
        art.select(tmp_path, {"batch": result["batch"], "ratings": ratings})
    assert "decision" not in art.latest(tmp_path)["last"]


@pytest.mark.parametrize(
    "scores,status",
    [(grades(90, 90, 90), "tie"), (grades(72, 60, 40), "below_threshold")],
)
def test_no_automatic_favorite(tmp_path, scores, status):
    card = art.analyze(tmp_path, dict(scene(), images=submissions()))
    result = art.select(tmp_path, {"batch": card["batch"], "ratings": scores})
    assert result["status"] == status and result["winner"] is None
    with pytest.raises(ValueError):
        art.selected_image(tmp_path, card["batch"])


def test_stale_detection(tmp_path):
    card = art.analyze(tmp_path, dict(scene(), images=submissions()))
    with sqlite3.connect(tmp_path / "art-review.sqlite") as db:
        db.execute(
            "UPDATE candidates SET raw=? WHERE provider='minimax'", (b"mutated",)
        )
    with pytest.raises(ValueError, match="内容变化"):
        art.select(tmp_path, {"batch": card["batch"], "ratings": grades()})


def test_hashes_permit_revocation_without_deanonymizing(tmp_path):
    def sha(url):
        return hashlib.sha256(base64.b64decode(url.partition(",")[2])).hexdigest()

    brief = scene()
    images = submissions()
    review = art.analyze(tmp_path, dict(brief, images=images))
    expected = {sha(brief["reference"])} | {sha(x) for x in images.values()}
    assert art.source_hashes(tmp_path, review["batch"]) == sorted(expected)
    with pytest.raises(ValueError):
        art.source_hashes(tmp_path / "other", review["batch"])
    images.pop("seedream")
    missing = art.analyze(tmp_path, dict(brief, images=images))
    assert len(art.source_hashes(tmp_path, missing["batch"])) == 3
