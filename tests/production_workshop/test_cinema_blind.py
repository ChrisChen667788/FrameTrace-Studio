"""Blind comparison via MockTransport only. Never connect to a model or start a daemon."""

import base64
import hashlib
import io
import json
import random

import httpx
import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from frametrace import cinema_vision as vision
from tools import cinema_blind as blind

MODEL = "local:v1"
SECRET = "private-evidence-do-not-forward"
CLIENT = httpx.Client


@pytest.fixture(autouse=True)
def forbid_http(monkeypatch):
    def block(*args, **kw):
        pytest.fail("Unexpected HTTP call")

    monkeypatch.setattr(vision.httpx, "Client", block)


def image(path, color, tag, size=(640, 360)):
    metadata = PngInfo()
    metadata.add_text("File", f"/{SECRET}/{tag}/case.blend")
    Image.new("RGB", size, color).save(path, pnginfo=metadata)


@pytest.fixture()
def bank(tmp_path):
    root = tmp_path / SECRET
    root.mkdir()
    blind.save(
        root / "protocol.json",
        {
            "worker": blind.digest(blind.WORKER),
            "prompt": vision.prompt("rotor"),
            "expected": blind.EXPECT,
            "source": SECRET,
        },
    )
    records = {}
    for i, case in enumerate(blind.EXPECT):
        path = root / case / "frame.png"
        path.parent.mkdir()
        image(path, (255, 255, 255) if case == "lighting" else (i * 40, 10, 40), case)
        records[case] = {"sha256": blind.digest(path), "private": SECRET}
    blind.save(root / "verified.json", records)
    return root


def mock_server(monkeypatch, port, answer):
    requests = []

    def handler(request):
        assert request.method == "POST"
        assert request.url.host == "127.0.0.1" and request.url.port == port
        assert request.url.scheme == "http" and not request.url.query
        assert "authorization" not in request.headers
        assert SECRET.encode() not in request.content
        payload = json.loads(request.content)
        assert payload["model"] == MODEL
        requests.append(request.url.path)
        if request.url.path == "/api/show":
            assert payload == {"model": MODEL}
            return httpx.Response(200, json={"capabilities": ["vision"]})
        assert request.url.path == "/api/chat"
        (msg,) = payload["messages"]
        assert msg["role"] == "user" and msg["content"] == vision.prompt("rotor")
        (image_text,) = msg["images"]
        binary = base64.b64decode(image_text, validate=True)
        assert SECRET.encode() not in binary
        with Image.open(io.BytesIO(binary)) as im:
            assert im.size == (640, 360) and not im.info
        result = answer(hashlib.sha256(binary).hexdigest())
        if isinstance(result, httpx.Response):
            return result
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": json.dumps(result)},
                "done": True,
                "done_reason": "stop",
                "model": MODEL,
                "debug": SECRET,
            },
        )

    def client(**options):
        assert not options["follow_redirects"] and not options["trust_env"]
        return CLIENT(transport=httpx.MockTransport(handler), **options)

    monkeypatch.setattr(vision.httpx, "Client", client)
    return requests


def read(path):
    return json.loads(path.read_bytes())


@pytest.mark.parametrize("port", [1024, 15558, 65535])
def test_shuffle_locked_inputs_and_loopback_port(monkeypatch, tmp_path, bank, port):
    dest = tmp_path / "trial"
    pixels = blind.prepare(bank)
    expected = sorted(pixels)
    random.Random(138).shuffle(expected)
    seen = []

    def answer(key):
        assert read(dest / "locked.json")["input"] == expected
        seen.append(key)
        label = blind.EXPECT[pixels[key][0]] or "plastic"
        return [{"label": label, "bbox_2d": [120, 125, 695, 710]}]

    requests = mock_server(monkeypatch, port, answer)
    result = blind.run(bank, dest, MODEL, port)
    assert requests == ["/api/show", "/api/chat"] * 5
    assert seen == expected and len(set(seen)) == len(blind.EXPECT)
    assert result["case_order"] == [pixels[key][0] for key in expected]
    assert result["case_order"] != list(blind.EXPECT)
    assert result["hits"] == 4 and result["new_hits_vs_control"] == 3
    assert result["cases"]["control"]["hit"] is None
    assert result["valid"] == 5 and result["signed_off"] is False
    assert result == read(dest / "results.json")
    lock = read(dest / "locked.json")
    assert lock["port"] == port and lock["model"] == MODEL
    assert (
        lock["question"] == hashlib.sha256(vision.prompt("rotor").encode()).hexdigest()
    )
    assert lock["source"] == blind.digest(bank / "protocol.json")
    assert lock["verification"] == blind.digest(bank / "verified.json")
    for i, key in enumerate(seen):
        report = read(dest / f"{i}.json")
        assert report["frames"][0]["input_sha256"] == key
        assert report["receipt"]["calls"] == 1
    assert all(SECRET not in f.read_text() for f in dest.iterdir())
    with pytest.raises(FileExistsError):
        blind.run(bank, dest, MODEL, port)
    assert len(seen) == 5


def test_unusable_replies_stay_in_denominator_without_retry(
    monkeypatch, tmp_path, bank
):
    dest = tmp_path / "partial"
    pixels = blind.prepare(bank)

    def reply(key):
        case = pixels[key][0]
        if case == "control":
            raise httpx.ReadTimeout(SECRET)
        if case == "material":
            return httpx.Response(307, headers={"Location": "https://invalid.example"})
        if case == "lighting":
            return [{"label": SECRET, "bbox_2d": [0, 0, 20, 20]}]
        if case == "composition":
            return httpx.Response(200, content=b"x" * 65537)
        return [{"label": "penetration", "bbox_2d": [0, 0, 250, 300]}]

    requests = mock_server(monkeypatch, 11434, reply)
    result = blind.run(bank, dest, MODEL, 11434)
    assert result["valid"] == 1 and result["interventions"] == 4 and result["hits"] == 1
    assert result["new_hits_vs_control"] is None
    assert len(result["wall_seconds"]) == 5
    assert len(list(dest.glob("*.failure.json"))) == 4
    assert result["cases"]["lighting"]["decision"] == "inspect"
    assert all(SECRET not in f.read_text() for f in dest.iterdir())
    assert requests == ["/api/show", "/api/chat"] * 5


def test_local_failure_does_not_reveal_error_or_path(monkeypatch, tmp_path, bank):
    snapshots = []

    def failure(shot, paths, **opts):
        (path,) = paths
        assert SECRET not in str(path)
        assert path.parent.name not in blind.EXPECT
        snapshots.append(path)
        raise ValueError(SECRET)

    monkeypatch.setattr(blind, "review", failure)
    dest = tmp_path / "failed"
    result = blind.run(bank, dest, MODEL, 12457)
    assert result["valid"] == result["hits"] == 0
    assert result["interventions"] == 4
    assert len(snapshots) == 5 and not any(p.exists() for p in snapshots)
    assert all(SECRET not in p.read_text() for p in dest.iterdir())


@pytest.mark.parametrize(
    "port", [0, 1, 1023, -1, 65536, 11434.0, True, None, "11434", "11434/path"]
)
def test_reject_invalid_port_before_read_or_dispatch(tmp_path, port):
    out = tmp_path / "forbidden"
    with pytest.raises(ValueError, match="端口"):
        blind.run(tmp_path / "missing", out, MODEL, port)
    with pytest.raises(ValueError, match="端口"):
        vision.review("rotor", [], ollama=MODEL, port=port)
    assert not out.exists()


@pytest.mark.parametrize(
    "model",
    ["cloud:latest", "a:CLOUD", "file/name", "http://host", None, True, "x" * 81],
)
def test_model_route_validation_precedes_io(tmp_path, model):
    with pytest.raises(ValueError, match="模型"):
        blind.run(tmp_path / "missing", tmp_path / "out", model, 11434)


@pytest.mark.parametrize(
    "bad",
    [
        "sha",
        "copied_pixels",
        "truncated",
        "wrong_size",
        "nonobject",
        "bad_record",
        "extra",
        "missing",
        "wrong_worker",
        "question",
        "answer_key",
        "duplicate_key",
        "symlink",
        "folder_link",
        "manifest_link",
    ],
)
def test_any_bad_fixture_blocks_entire_run(bank, tmp_path, bad):
    record = bank / "verified.json"
    cases = read(record)
    path = bank / "lighting" / "frame.png"
    protocol = bank / "protocol.json"
    rules = read(protocol)
    if bad == "sha":
        cases["lighting"]["sha256"] = "0" * 64
    elif bad == "copied_pixels":
        image(path, (0, 10, 40), "different-info")
        cases["lighting"]["sha256"] = blind.digest(path)
        assert cases["lighting"]["sha256"] != cases["control"]["sha256"]
    elif bad == "truncated":
        path.write_bytes(b"broken")
        cases["lighting"]["sha256"] = blind.digest(path)
    elif bad == "wrong_size":
        image(path, "white", "test", (320, 180))
        cases["lighting"]["sha256"] = blind.digest(path)
    elif bad == "nonobject":
        cases = []
    elif bad == "bad_record":
        cases["lighting"] = None
    elif bad == "extra":
        cases["fake"] = {}
    elif bad == "missing":
        del cases["lighting"]
    elif bad == "wrong_worker":
        rules["worker"] = "wrong"
    elif bad == "question":
        rules["prompt"] = SECRET
    elif bad == "answer_key":
        rules["expected"]["material"] = "mirror"
    record.write_text(json.dumps(cases))
    protocol.write_text(json.dumps(rules))
    if bad == "duplicate_key":
        protocol.write_text('{"prompt":"unsolicited",' + json.dumps(rules)[1:])
    if bad in ("symlink", "folder_link", "manifest_link"):
        source = {"symlink": path, "folder_link": path.parent, "manifest_link": record}[
            bad
        ]
        target = source.rename(tmp_path / "moved")
        source.symlink_to(target, target_is_directory=target.is_dir())
    with pytest.raises(ValueError):
        blind.run(bank, tmp_path / "blocked", MODEL, 11434)
    assert not (tmp_path / "blocked").exists()


@pytest.mark.parametrize(
    "variant",
    ["edited", "edited_on_failure", "changed_later", "changed_rules", "wrong_input"],
)
def test_mutation_is_not_a_model_miss(monkeypatch, tmp_path, bank, variant):
    pixels = blind.prepare(bank)
    output = tmp_path / "tamper"
    count = 0

    def mutate(shot, paths, **options):
        nonlocal count
        count += 1
        info, _ = vision._frame(paths[0])
        key = info["input_sha256"]
        if variant in ("edited", "edited_on_failure"):
            pixels[key][1].write_bytes(b"changed")
            if variant == "edited_on_failure":
                raise ValueError(SECRET)
        elif variant == "changed_later" and count == 1:
            next_key = read(output / "locked.json")["input"][1]
            pixels[next_key][1].write_bytes(b"changed")
        elif variant == "changed_rules":
            (bank / "protocol.json").write_bytes(b"{}")
        elif variant == "wrong_input":
            info["input_sha256"] = "bad"
        return {"frames": [info | {"boxes": []}], "proposal": {"decision": "keep"}}

    monkeypatch.setattr(blind, "review", mutate)
    with pytest.raises(ValueError):
        blind.run(bank, output, MODEL, 11434)
    assert (output / "locked.json").exists() and not (output / "results.json").exists()
    if variant != "changed_rules":
        assert count == 1
