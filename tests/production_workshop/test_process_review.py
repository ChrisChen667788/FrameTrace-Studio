import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from frametrace import scene_provider
from frametrace.process_review import choose, metrics, prompt, propose
from frametrace.process_shot import BASE, KEYS, decision, mitigate, photo_settings
from tools import process_reel as reel
from tools.process_cut import audit, curve, tone


def rows(mean=108, dark=1, bright=1, detail=18):
    return [
        {"mean": mean, "sd": 44, "edge": detail, "black_pct": dark, "white_pct": bright}
        for _ in KEYS
    ]


def candidate(**changes):
    return {"decision": "revise", "diagnosis": "暗处偏低", "controls": BASE | changes}


@pytest.mark.parametrize(
    "patch",
    [
        {"ev": 0.8},
        {"shutter": 0.1},
        {"shutter": True},
        {"fill": 0},
        {"rim": float("nan")},
        {"extra": 0.3},
        {},
    ],
)
def test_model_cannot_change_rig_or_exceed_bounds(patch):
    with pytest.raises(ValueError):
        decision(json.dumps(candidate(**patch)))


def test_valid_only_one_decision_and_no_code():
    obj = candidate(ev=0.3)
    raw = json.dumps(obj)
    assert decision(raw) == obj
    for invalid in (
        None,
        raw + "\\npass",
        raw.replace("{", '{"decision":"keep",', 1),
        json.dumps(obj | {"python": "print(1)"}),
    ):
        with pytest.raises(ValueError):
            decision(invalid)


@pytest.mark.parametrize("bad", [float("inf"), 0.5 - 5, False, "source.png", {}])
def test_input_to_model_is_numeric_and_bounded(bad):
    seq = rows()
    seq[2]["edge"] = bad
    with pytest.raises(ValueError):
        prompt("charge", seq)
    with pytest.raises(ValueError):
        prompt("private/path", rows())
    with pytest.raises(ValueError):
        metrics(seq[:4])


def test_automatic_keep_revise_and_fallback():
    clean = rows()
    initial = rows(87, 7)
    first = rows(98, 5, 2.1)
    lost = choose(initial, first)
    assert (
        lost["selected"] == "initial" and lost["after"]["loss"] < lost["before"]["loss"]
    )
    protected = mitigate(lost | {"attempted": True}, BASE | {"ev": 0.25})
    assert protected["ev"] == 0.09 and protected["rim"] == 0.88
    assert choose(initial, rows(96, 5, 1.9))["selected"] == "revision"
    assert choose(initial, rows(105, detail=2))["selected"] == "initial"
    assert choose(clean, clean)["selected"] == "initial"
    assert propose("mill", clean)["proposal"]["decision"] == "keep"


def test_numeric_dispatch_and_replay(monkeypatch, tmp_path):
    calls = []
    result = candidate(ev=0.1)

    def generate(text, **kwargs):
        assert kwargs["profile"] == "test"
        assert str(tmp_path) not in text
        calls.append(text)
        return {"status": 200}, json.dumps(result)

    monkeypatch.setattr(scene_provider, "generate", generate)
    data = rows(80)
    assert propose("mill", data, profile="test")["proposal"] == result
    file = tmp_path / "replay.json"
    file.write_text(json.dumps(result))
    assert propose("mill", data, replay=file)["proposal"] == result
    with pytest.raises(ValueError):
        propose("mill", data, replay=file, profile="test")
    assert len(calls) == 1
    data[0]["photo"] = "untrusted"
    with pytest.raises(ValueError):
        propose("mill", data, profile="test")
    assert len(calls) == 1


def test_photo_isolation():
    row = {
        "tint_linear": [0.9, 1.0, 1.1],
        "srgb": "#123abc",
        "wear": 0.1,
        "variation": 0.2,
        "views": 1,
    }
    doc = {
        "schema": "frametrace.photo-finish.v1",
        "scope": "photographic_appearance_only",
        "materials": {"drum": row, "ore": row},
        "evidence": ["private location"],
    }
    assert photo_settings(doc) == {"drum": row}
    for bad in [
        {"wear": 4},
        {"tint_linear": [0, 0, 0]},
        {"views": 0},
        {"file": "/tmp/other"},
    ]:
        with pytest.raises(ValueError):
            photo_settings(doc | {"materials": {"drum": row | bad}})


def test_exposure_curve_monotone_and_smoothed():
    levels = curve([85] * 48 + [140] * 48)
    assert len(levels) == 96 and levels[0] > 0 > levels[-1] and levels[49] < levels[48]
    ramp = Image.new("RGB", (256, 1))
    ramp.putdata([(i, i, i) for i in range(256)])
    for offset in (-9, 0, 23):
        image = tone(ramp, offset)
        values = [image.getpixel((i, 0))[0] for i in range(256)]
        assert values == sorted(values) and values[-1] == 255
    with pytest.raises(ValueError):
        curve([0] * 95)
    with pytest.raises(ValueError):
        audit([])


def test_reservation_never_duplicates_review(tmp_path, monkeypatch):
    src = tmp_path / "src"
    src.mkdir()
    (src / "scene.blend").write_bytes(b"demo")
    draft = tmp_path / "initial"
    draft.mkdir()
    for n in KEYS:
        Image.new("RGB", (32, 18), "gray").save(draft / f"{n:04d}.png")
    reel.save(
        draft / "task.json",
        {
            "shot": "steam",
            "controls": BASE,
            "draft": True,
            "source": reel.digest(src / "scene.blend"),
        },
    )
    calls = []

    def generate(text, **kwargs):
        calls.append(text)
        return {"status": 500}, None

    monkeypatch.setattr(scene_provider, "generate", generate)
    with pytest.raises(ValueError):
        reel.examine(tmp_path, src, profile="invalid")
    with pytest.raises(FileExistsError):
        reel.examine(tmp_path, src, profile="invalid")
    assert len(calls) == 1 and not (tmp_path / "review.json").exists()


def test_frontend_contract_preview(tmp_path, monkeypatch):
    args = SimpleNamespace(
        source=Path("test"),
        output=tmp_path / "draft",
        shot="steam",
        device="CPU",
        finish=None,
        profile=None,
        config=None,
        replay=None,
        render=False,
    )
    calls = []
    monkeypatch.setattr(reel, "take", lambda *a, **kw: calls.append("preview"))
    monkeypatch.setattr(reel, "examine", lambda *a, **kw: calls.append("review"))
    monkeypatch.setattr(reel, "recover", lambda *a: {"selected": "initial"})
    reel.run(args)
    assert calls == ["preview", "review"]
    with pytest.raises(FileExistsError):
        reel.run(args)
    args.finish = tmp_path / "bad"
    with pytest.raises(ValueError):
        reel.run(args)


def test_equal_length_swap_and_short_decode(monkeypatch):
    from tools import process_cut as cut

    first = Image.new("RGB", (160, 90), "red")
    second = Image.new("RGB", (160, 90), "blue")
    monkeypatch.setattr(
        cut.subprocess,
        "check_output",
        lambda *args, **kw: first.tobytes() + second.tobytes(),
    )
    assert cut.verify_composite("demo", [first, second]) == [0, 0]
    with pytest.raises(ValueError, match="第 1 帧"):
        cut.verify_composite("demo", [second, first])
    with pytest.raises(ValueError, match="帧数"):
        cut.verify_composite("demo", [first])


def test_join_requires_mechanical_continuity(monkeypatch):
    import math

    from tools import process_cut as cut

    def axis(rpm, last=0):
        return {"rpm": rpm, "first": last + rpm * math.tau / 1440, "last": last}

    axes = {"Mill.Drum": axis(3.5), "Mill.Drive": axis(-3.5 * 164 / 23)}
    clip = {"samples": [{}] * 96, "sha256": "digest"}
    table = {}
    for name in cut.SHOTS:
        table[name] = {
            "verified.json": {
                "clip": "digest",
                "scene": "digest",
                "timing": {"frames": 96},
                "flash_candidates": [],
            },
            "task.json": {"shot": name, "source": "source", "finish": None},
            "reopened.json": {
                "shot": name,
                "scene": "digest",
                "external_paths": 0,
                "axes": {k: v.copy() for k, v in axes.items()},
            },
            "clip.json": clip,
            "scene.json": {"scene": "digest", "task": "digest"},
        }
    monkeypatch.setattr(cut, "read", lambda p, k: table[p.name][k])
    monkeypatch.setattr(cut, "digest", lambda p: "digest")
    folders = [Path(k) for k in cut.SHOTS]
    assert max(cut.audit(folders)[1].values()) < 1e-8
    with pytest.raises(ValueError):
        cut.audit(folders[::-1])
    table["charge"]["reopened.json"]["axes"]["Mill.Drum"]["first"] += 0.2
    with pytest.raises(ValueError, match="相位"):
        cut.audit(folders)
    table["mill"]["verified.json"]["flash_candidates"] = [3]
    with pytest.raises(ValueError, match="异常帧"):
        cut.audit(folders)


def test_cut_cli_routes_font_and_directories(monkeypatch):
    from tools import process_cut as cut

    captures = []

    def save(clips, photo, font_path, dest):
        captures.append((clips, photo, font_path, dest))

    monkeypatch.setattr(cut, "create", save)
    cut.main(
        [
            "a",
            "b",
            "c",
            "d",
            "--photo",
            "source.jpg",
            "--font",
            "family.ttc",
            "--dest",
            "cut",
        ]
    )
    assert captures == [
        ([Path(k) for k in "abcd"], Path("source.jpg"), Path("family.ttc"), Path("cut"))
    ]
