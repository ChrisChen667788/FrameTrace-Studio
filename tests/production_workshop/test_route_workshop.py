import json

import pytest

from tools.route_workshop import compile_plan, route


@pytest.fixture
def plan():
    return {
        "schema": "frametrace.route.v1",
        "fps": 24,
        "shots": [
            {
                "id": "S01",
                "intent": "site",
                "scope": "现场记录",
                "claim": "排料方向",
                "evidence": "原片#12",
                "timing": {"mode": "locked", "in": 0, "out": 24},
                "audio": "source",
                "candidates": [
                    {
                        "kind": "field",
                        "media": "clips/12.mp4",
                        "sha256": "a" * 64,
                        "audio": "source",
                        "frames": 24,
                        "reviewed": True,
                        "rights": {
                            "status": "granted",
                            "use": "local_review",
                            "reference": "本地审阅",
                        },
                        "evidence": "原片#12",
                    }
                ],
            }
        ],
    }


@pytest.mark.parametrize(
    "change",
    [
        {"reviewed": 1},
        {"reviewed": False},
        {"rights": " "},
        {"rights": {"status": "revoked", "use": "local_review", "reference": "原项目"}},
        {"rights": {"status": "granted", "use": "other", "reference": "原项目"}},
        {"evidence": "other"},
        {"kind": "generated"},
        {"frames": 23},
        {"audio": "silent"},
        {"frames": 24.0},
    ],
)
def test_no_ineligible_fallback(plan, change):
    plan["shots"][0]["candidates"][0].update(change)
    with pytest.raises(ValueError, match="没有符合"):
        route(plan)


def test_timing_and_selection(plan):
    shot = plan["shots"][0]
    source = shot["candidates"][0]
    plan["shots"].extend(
        [
            dict(
                shot,
                id="S02",
                intent="mechanism",
                timing={"mode": "voice", "ms": 1001},
                candidates=[
                    dict(source, kind=kind, frames=25)
                    for kind in ("engineering_diagram", "section")
                ],
            ),
            dict(
                shot,
                id="S03",
                intent="story",
                timing={"mode": "event", "frames": 24},
                cues=[{"frame": 0, "label": "人物"}, {"frame": 21, "label": "动作"}],
                candidates=[dict(source, kind="pen_strokes")],
            ),
            dict(shot, id="S04", timing={"mode": "locked", "in": 73, "out": 97}),
        ]
    )
    steps = route(plan)["shots"]
    assert [s["start"] for s in steps] == [0, 24, 49, 73]
    assert steps[1]["kind"] == "section"
    assert steps[2]["cues"][1]["label"] == "动作"
    plan["shots"][1]["timing"]["ms"] = 1000
    plan["shots"][1]["candidates"][0]["frames"] = 24
    with pytest.raises(ValueError, match="不连续"):
        route(plan)


@pytest.mark.parametrize("cues", [[], [24], [2, 2], [4, 1], [False], [-1]])
def test_anchors(plan, cues):
    plan["shots"][0].update(
        timing={"mode": "event", "frames": 24},
        cues=[{"frame": f, "label": "字"} for f in cues],
    )
    with pytest.raises(ValueError, match="锚点"):
        route(plan)


def test_ambiguity_and_ids(plan):
    shot = plan["shots"][0]
    shot["candidates"] *= 2
    with pytest.raises(ValueError, match="裁决"):
        route(plan)
    shot["candidates"].pop()
    plan["shots"].append(shot)
    with pytest.raises(ValueError, match="重复"):
        route(plan)


def test_never_replace_existing_or_emit_unsafe_paths(plan, tmp_path):
    original = tmp_path / "in.json"
    target = tmp_path / "out.json"
    original.write_text(json.dumps(plan))
    compile_plan(original, target)
    assert json.loads(target.read_text()) == route(plan)
    with pytest.raises(FileExistsError):
        compile_plan(original, target)
    plan["shots"][0]["candidates"][0]["media"] = "../12.mp4"
    original.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="相对"):
        compile_plan(original, tmp_path / "bad.json")
    assert not (tmp_path / "bad.json").exists()
