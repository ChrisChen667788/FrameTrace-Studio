"""Offline model transport checks. All calls are forced through a mock."""

import json
from pathlib import Path

import httpx
import pytest

from frametrace import scene_provider as sp

PRIMARY = "gpt-6.3-astra"
BACKUP = "gpt-6.2-sol"
KEY = "example-fixture-only"


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("https_proxy", raising=False)
    monkeypatch.delenv("HTTPS_PROXY", raising=False)
    monkeypatch.setenv("SCENE_TEST_TOKEN", KEY)
    host = tmp_path / ".workbuddy"
    host.mkdir()
    profiles = [
        {"id": PRIMARY, "url": sp._OPENAI, "apiKey": KEY},
        {"id": BACKUP, "url": sp._OPENAI + "/chat/completions", "apiKey": KEY + "2"},
        {
            "id": "MiniMax-M4",
            "url": "http://127.0.0.1:9988/v1/chat/completions",
            "apiKey": KEY,
            "compat": {"maxTokensField": "max_completion_tokens"},
        },
    ]
    (host / "models.json").write_text(json.dumps(profiles))
    calls = []
    responses = []

    def handler(request):
        calls.append(request)
        return responses.pop(0)

    original = httpx.Client

    def client(**kw):
        assert not kw["follow_redirects"] and not kw["trust_env"]
        return original(transport=httpx.MockTransport(handler), **kw)

    monkeypatch.setattr(httpx, "Client", client)
    return calls, responses


def config(tmp_path, **kwargs):
    data = {
        "endpoint": "https://example.invalid/v1/chat/completions",
        "api_key_env": "SCENE_TEST_TOKEN",
        "model": "model-v2",
        "protocol": "chat_completions",
    }
    p = tmp_path / "provider.json"
    p.write_text(json.dumps({**data, **kwargs}))
    return p


def test_same_model_quota_only(server):
    calls, replies = server
    replies.extend(
        [
            httpx.Response(429, json={"error": {"code": "insufficient_quota"}}),
            httpx.Response(
                200,
                json={
                    "status": "completed",
                    "model": PRIMARY,
                    "output": [
                        {
                            "type": "message",
                            "content": [{"type": "output_text", "text": "{}"}],
                        }
                    ],
                    "usage": {"input_tokens": 2, "output_tokens": 1},
                    "balance": 2.5,
                    "currency": "USD",
                },
            ),
        ]
    )
    meta, text = sp.generate("demo", profile=PRIMARY, fallback=BACKUP, max_tokens=1337)
    assert text == "{}" and meta["usage"]["total_tokens"] == 3
    assert meta["balance"] == {"amount": 2.5, "currency": "USD"}
    assert len(calls) == len(meta["attempts"]) == 2
    assert calls[0].headers["Authorization"] != calls[1].headers["Authorization"]
    for request in calls:
        payload = json.loads(request.content)
        assert payload["model"] == PRIMARY and payload["max_output_tokens"] == 1337
        assert payload["store"] is False
    assert KEY not in str(meta)


@pytest.mark.parametrize("code", [302, 401, 429, 503])
def test_nonquota_errors_do_not_retry_or_follow(server, code):
    calls, replies = server
    replies.append(
        httpx.Response(
            code,
            json={"error": {"message": KEY, "code": "rate_limit"}},
            headers={"Location": "https://invalid.example"},
        )
    )
    meta, text = sp.generate("test", profile=PRIMARY, fallback=BACKUP)
    assert len(calls) == 1 and text is None and meta["status"] == code
    assert KEY not in str(meta)


@pytest.mark.parametrize(
    "config_override",
    [
        {"endpoint": "http://example.invalid"},
        {"endpoint": "https://name:secret@example.invalid/api"},
        {"endpoint": "https://example.invalid/api?secret=x"},
        {"model": "bad\nname"},
        {"api_key_env": "MISSING_SCENE_TOKEN_FIXTURE"},
        {"api_key": KEY},
        {"protocol": "not-a-protocol"},
    ],
)
def test_reject_configuration(server, tmp_path, config_override):
    meta, text = sp.generate("test", config=config(tmp_path, **config_override))
    assert not server[0] and meta["issue"] == "invalid_configuration" and text is None


def test_app_only_profile_never_contacts_local_proxy(server):
    meta, text = sp.generate("test", profile="MiniMax-M4")
    assert meta["issue"] == "invalid_configuration" and not server[0] and text is None


def test_minimax_chat(server, tmp_path):
    calls, replies = server
    replies.append(
        httpx.Response(
            200,
            json={
                "model": "MiniMax-M4",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": "{}", "reasoning_content": "ignored"},
                    }
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 1, "comment": KEY},
            },
        )
    )
    meta, text = sp.generate("test", config=config(tmp_path, model="MiniMax-M4"))
    body = json.loads(calls[0].content)
    assert body["max_tokens"] == 2600
    assert text == "{}" and meta["usage"] == {
        "input_tokens": 5,
        "output_tokens": 1,
        "total_tokens": 6,
    }
    assert KEY not in str(meta)


def test_custom_messages(server, tmp_path):
    calls, replies = server
    replies.append(
        httpx.Response(
            200,
            json={
                "model": "model-v2",
                "content": [
                    {"type": "thinking", "thinking": "internal"},
                    {"type": "text", "text": "ok"},
                ],
                "stop_reason": "end_turn",
            },
        )
    )
    meta, text = sp.generate(
        "test",
        config=config(
            tmp_path, protocol="messages", endpoint="http://[::1]:8900/v1/messages"
        ),
    )
    assert meta["actual"] == "model-v2" and text == "ok"
    assert (
        calls[0].headers["x-api-key"] == KEY and "authorization" not in calls[0].headers
    )


@pytest.mark.parametrize(
    "model,finish,content",
    [
        ("unknown", "stop", "{}"),
        ("model-v2", "length", "{}"),
        ("model-v2", "stop", KEY),
        ("model-v2", "stop", ""),
    ],
)
def test_bad_response(server, tmp_path, model, finish, content):
    server[1].append(
        httpx.Response(
            200,
            json={
                "model": model,
                "choices": [{"finish_reason": finish, "message": {"content": content}}],
            },
        )
    )
    meta, text = sp.generate("test", config=config(tmp_path))
    assert text is None and "issue" in meta and KEY not in str(meta)


def test_proxy_profile_and_token_boundaries(server, tmp_path, monkeypatch):
    for options in (
        {"max_tokens": 0},
        {"max_tokens": True},
        {"max_tokens": 8193},
        {"fallback": "MiniMax-M4"},
        {"config": config(tmp_path)},
    ):
        assert (
            sp.generate("test", profile=PRIMARY, **options)[0]["issue"]
            == "invalid_configuration"
        )
    monkeypatch.setenv("HTTPS_PROXY", "http://invalid.example")
    assert sp.generate("test", profile=PRIMARY)[0]["issue"] == "invalid_configuration"
    monkeypatch.delenv("HTTPS_PROXY")
    p = tmp_path / ".workbuddy/models.json"
    profiles = json.loads(p.read_bytes())
    p.write_text(json.dumps(profiles + profiles))
    assert sp.generate("test", profile=PRIMARY)[0]["issue"] == "invalid_configuration"
    profiles[0]["url"] = "https://invalid.example"
    p.write_text(json.dumps(profiles))
    assert sp.generate("test", profile=PRIMARY)[0]["issue"] == "invalid_configuration"
    assert not server[0]
