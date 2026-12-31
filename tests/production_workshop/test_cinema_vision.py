"""Pixel and replay contracts, no daemon, external account, or GPU required."""

import base64
import io
import json

import httpx
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from frametrace import cinema_vision as v
from tools.cinema_review import main


@pytest.fixture()
def frames(tmp_path):
    paths = []
    for idx, color in enumerate(("red", "blue", "green")):
        path = tmp_path / f"private-name-{idx}.png"
        info = PngInfo()
        info.add_text("File", "private-source")
        Image.new("RGB", (1280, 720), color).save(path, pnginfo=info)
        paths.append(path)
    return paths


def labels(**overrides):
    return {
        key: {
            "issue": overrides.get(key, "none"),
            "zone": "MC" if key in overrides else "unknown",
        }
        for key in v.ISSUES
    }


def response(content):
    return {
        "model": "local:test",
        "message": {"role": "assistant", "content": json.dumps(content)},
        "eval_count": 123,
        "prompt_eval_count": 234,
        "done": True,
        "done_reason": "stop",
        "untrusted": "private-source",
    }


def ollama(monkeypatch, replies):
    real = httpx.Client
    calls = []

    def handler(request):
        assert request.method == "POST"
        assert request.url.host == "127.0.0.1"
        assert request.url.port == 11434
        assert "authorization" not in request.headers
        assert b"private-" not in request.content
        calls.append((request.url.path, json.loads(request.content)))
        item = replies[len(calls) - 1]
        if isinstance(item, Exception):
            raise item
        if isinstance(item, httpx.Response):
            return item
        return httpx.Response(200, json=item)

    def client(**kwargs):
        assert not kwargs["trust_env"] and not kwargs["follow_redirects"]
        return real(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(v.httpx, "Client", client)
    return calls


def test_pixels_are_resized_sanitised_and_bound_to_exact_input(monkeypatch, frames):
    calls = ollama(
        monkeypatch,
        [
            {"capabilities": ["vision"]},
            response([{"label": "crushed", "bbox_2d": [0, 0, 300, 300]}]),
        ],
    )
    doc = v.review("drum", frames[:1], ollama="local:test")
    assert [path for path, _ in calls] == ["/api/show", "/api/chat"]
    api = calls[-1][1]
    assert api["think"] is False and api["stream"] is False
    assert api["format"] == v.response_schema()
    (msg,) = api["messages"]
    binary = base64.b64decode(msg["images"][0])
    im = Image.open(io.BytesIO(binary))
    assert im.size == (768, 432)
    assert im.getpixel((0, 0)) == (255, 0, 0)
    assert not im.info and b"private-source" not in binary
    assert "private" not in json.dumps(doc)
    assert v._sha(binary) == doc["frames"][0]["input_sha256"]
    assert v._sha(frames[0].read_bytes()) == doc["frames"][0]["sha256"]
    assert doc["proposal"]["decision"] == "inspect"
    assert doc["proposal"]["controls"] == v.BASE
    assert doc["frames"][0]["pixel_checks"][0]["clipped"] == 0
    assert doc["receipt"]["usage"] == [{"eval_count": 123, "prompt_eval_count": 234}]


def test_manifest_only_and_invalid_routes_make_no_request(monkeypatch, frames):
    calls = ollama(monkeypatch, [])
    doc = v.review("wet", frames)
    assert doc["proposal"] is None and doc["receipt"]["mode"] == "manifest"
    for model in (
        "cloud:latest",
        "foo:cloud",
        "https://other",
        "ai/model",
        "",
        [],
        True,
    ):
        with pytest.raises(ValueError):
            v.review("wet", frames[:1], ollama=model)
    with pytest.raises(ValueError):
        v.review("rotor", frames, ollama="local:test", replay=frames[0])
    with pytest.raises(ValueError):
        v.review("private prompt", frames, ollama="local:test")
    assert not calls


@pytest.mark.parametrize(
    "info",
    [
        {"capabilities": ["completion"]},
        {"capabilities": ["vision"], "remote_model": "vision"},
        {"capabilities": ["vision"], "remote_host": "http://other"},
        {"capabilities": "vision"},
        httpx.Response(302, headers={"location": "http://other"}),
        httpx.TimeoutException("secret"),
    ],
)
def test_no_pixels_for_unsupported_or_remote_routes(monkeypatch, frames, info):
    calls = ollama(monkeypatch, [info])
    with pytest.raises(ValueError) as error:
        v.review("rotor", frames, ollama="local:test")
    assert "secret" not in str(error.value)
    assert calls == [("/api/show", {"model": "local:test"})]


@pytest.mark.parametrize(
    "item",
    [
        response([]) | {"model": "other"},
        response([]) | {"done_reason": "length"},
        response([]) | {"done": False},
        response([])
        | {"message": {"role": "assistant", "content": "{}", "tool_calls": [{}]}},
        response(labels(material="private-source")),
        response(labels() | {"execute": "private-source"}),
        response(labels() | {"lighting": {"issue": "blown", "zone": "private-source"}}),
        response([]) | {"message": {"role": "assistant", "content": '{"x":1,"x":1}'}},
        httpx.Response(200, content=b"a" * 65537),
        httpx.Response(200, content=b"not-json"),
    ],
)
def test_model_errors_are_not_success_or_retried(monkeypatch, frames, item):
    calls = ollama(monkeypatch, [{"capabilities": ["vision"]}, item])
    with pytest.raises(ValueError) as error:
        v.review("wet", frames, ollama="local:test")
    assert "private-source" not in str(error.value)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "params",
    [
        {"ev": float("inf")},
        {"fill": False},
        {"rim": 1.31},
        {"distance": 1.13},
        {"focus": 0.94},
        {"roughness": -0.071},
        {"script": 35},
    ],
)
def test_no_geometry_or_unbounded_edits(params):
    with pytest.raises(ValueError):
        v.controls(v.BASE | params)


def test_only_concordant_actionable_findings_can_revise():
    assert v.propose([labels()])["decision"] == "keep"
    action = labels(composition="cropped", material="mirror", lighting="blown")
    p = v.propose([action, action, labels()])
    assert p["decision"] == "revise"
    assert p["controls"] == v.BASE | {
        "distance": 1.085,
        "roughness": 0.045,
        "ev": -0.2,
        "rim": 0.85,
    }
    for rows in (
        [action, labels()],
        [action, action, labels(geometry="penetration")],
        [action, action, labels(lighting="crushed")],
        [labels(composition="defocus")],
        [labels(geometry="uncertain")],
        [labels() | {"lighting": {"issue": "flat", "zone": "unknown"}}],
    ):
        result = v.propose(rows)
        assert result["decision"] == "inspect" and result["inspect"]
        assert result["controls"] == v.BASE


def test_replay_requires_same_source_sequence_and_proposal(
    monkeypatch, frames, tmp_path
):
    calls = ollama(
        monkeypatch,
        [{"capabilities": ["vision"]}, response([]), response([])],
    )
    source = v.review("drum", frames[:2], ollama="local:test")
    file = tmp_path / "data.json"
    file.write_text(json.dumps(source))
    replay = v.review("drum", frames[:2], replay=file)
    assert replay["proposal"] == source["proposal"]
    assert replay["receipt"] == {"mode": "replay", "calls": 0}
    for shot, paths in (
        ("rotor", frames[:2]),
        ("drum", frames[1:]),
        ("drum", frames[1::-1]),
        ("drum", frames[:1]),
    ):
        with pytest.raises(ValueError):
            v.review(shot, paths, replay=file)
    for changes in (
        {"prompt_sha256": "stale"},
        {"proposal": source["proposal"] | {"controls": v.BASE | {"fill": True}}},
        {"proposal": source["proposal"] | {"controls": v.BASE | {"ev": 0.1}}},
        {"extra": "private-source"},
    ):
        file.write_text(json.dumps(source | changes))
        with pytest.raises(ValueError):
            v.review("drum", frames[:2], replay=file)
    assert len(calls) == 3


def test_duplicate_photos_do_not_make_a_majority(monkeypatch, frames):
    flag = response([{"label": "plastic", "bbox_2d": [0, 0, 300, 300]}])
    ollama(monkeypatch, [{"capabilities": ["vision"]}, flag, flag, response([])])
    doc = v.review("wet", [frames[0], frames[0], frames[1]], ollama="local:test")
    assert doc["proposal"]["decision"] == "inspect"


def test_replay_validates_receipts_before_reusing_model_name(
    monkeypatch, frames, tmp_path
):
    calls = ollama(monkeypatch, [{"capabilities": ["vision"]}, response([])])
    doc = v.review("drum", frames[:1], ollama="local:test")
    file = tmp_path / "review.json"
    original = doc["receipt"]
    for fields in (
        {"mode": "other"},
        {"model": "private/name"},
        {"calls": True},
        {"calls": 2},
        {"usage": []},
        {"usage": [{"eval_count": False}]},
        {"usage": [{"eval_count": -1}]},
        {"usage": [{"message": "private"}]},
        {"extra": 1},
    ):
        doc["receipt"] = original | fields
        file.write_text(json.dumps(doc))
        with pytest.raises(ValueError):
            v.review("drum", frames[:1], replay=file)
    file.write_text(json.dumps(doc | {"receipt": original}))
    replay = v.review("drum", frames[:1], replay=file)
    file.write_text(json.dumps(replay))
    assert v.review("drum", frames[:1], replay=file) == replay
    assert len(calls) == 2


def test_bad_inputs_rejected_before_any_request(monkeypatch, frames, tmp_path):
    calls = ollama(monkeypatch, [])
    wrong = tmp_path / "invalid.png"
    Image.new("RGB", (800, 600)).save(wrong)
    link = tmp_path / "link.png"
    link.symlink_to(frames[0])
    for paths in ([], frames * 3, [frames[0], wrong], [link]):
        with pytest.raises(ValueError):
            v.review("drum", paths, ollama="local:test")
    assert not calls


def test_cli_exclusive_and_private(monkeypatch, tmp_path, frames, capsys):
    calls = ollama(monkeypatch, [])
    out = tmp_path / "result.json"
    args = ["--shot", "rotor", "--output", str(out), str(frames[1])]
    main(args)
    assert not out.stat().st_mode & 0o077
    payload = out.read_bytes()
    with pytest.raises(SystemExit):
        main(["--ollama", "local:test", *args])
    assert out.read_bytes() == payload and not calls
    assert "private-name" not in str(capsys.readouterr())


def test_box_format_fences_and_rejection():
    frame = {"label": "mirror", "bbox_2d": [0, 100, 700, 400]}
    text = json.dumps([frame])
    assert v._boxes("```json\n" + text + "\n```") == v._boxes(text)
    assert v._boxes(text)[1]["material"] == {"issue": "mirror", "zone": "TC"}
    for invalid in (
        "I suggest " + text,
        "```json\n" + text + "\n```\ncode",
        json.dumps([frame, frame]),
        json.dumps([frame | {"execute": "foo"}]),
        json.dumps([frame | {"label": "other"}]),
        json.dumps([frame | {"bbox_2d": [0, 0, 0, 12]}]),
        json.dumps([frame | {"bbox_2d": [50, 30, 12, 12]}]),
        json.dumps([frame | {"bbox_2d": [0, 0, 10, 1001]}]),
        json.dumps([frame | {"bbox_2d": [False, 0, 600, 980]}]),
        json.dumps([frame | {"bbox_2d": [10, 10, 100]}]),
        json.dumps([frame | {"bbox_2d": [0, 0.01, 30, 75]}]),
    ):
        with pytest.raises(ValueError):
            v._boxes(invalid)


@pytest.mark.parametrize(
    "color, label, delta", [("white", "blown", -0.2), ("black", "crushed", 0.2)]
)
def test_only_measurable_clipping_can_suggest_exposure_change(
    monkeypatch, tmp_path, color, label, delta
):
    pic = tmp_path / "in.png"
    Image.new("RGB", (160, 90), color).save(pic)
    flag = response([{"label": label, "bbox_2d": [0, 0, 1000, 1000]}])
    ollama(monkeypatch, [{"capabilities": ["vision"]}, flag])
    doc = v.review("rotor", [pic], ollama="local:test")
    assert doc["proposal"]["decision"] == "revise"
    assert doc["proposal"]["controls"]["ev"] == delta
    check = doc["frames"][0]["pixel_checks"][0]
    assert check["clipped"] == check["pixels"] == 160 * 90
    assert check["supports_edit"]
    file = tmp_path / "saved.json"
    file.write_text(json.dumps(doc))
    assert v.review("rotor", [pic], replay=file)["proposal"] == doc["proposal"]
    check["clipped"] = 0
    file.write_text(json.dumps(doc))
    with pytest.raises(ValueError):
        v.review("rotor", [pic], replay=file)


def test_same_frame_can_have_two_distinct_marks_of_one_defect_but_one_vote():
    first = {"label": "plastic", "bbox_2d": [396, 487, 500, 583]}
    second = {"label": "plastic", "bbox_2d": [19, 487, 100, 583]}
    boxes, row = v._locate([first, second])
    assert boxes == [first, second]
    assert row["material"] == {"issue": "plastic", "zone": "MC"}
    assert v.propose([row, labels()])["decision"] == "inspect"
    with pytest.raises(ValueError):
        v._locate([first, second | {"label": "mirror"}])
