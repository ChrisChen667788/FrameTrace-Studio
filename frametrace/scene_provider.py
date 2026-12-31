"""Explicit model transport for scene direction. No auto-discovery or live calls on import."""

from __future__ import annotations

import json
import math
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._/:@+-]{0,159}")
_OPENAI = "https://api.openai.com/v1"
_LOOPBACK = ("127.0.0.1", "::1", "localhost")
_PROTOCOLS = {
    "responses": "responses",
    "openai-responses": "responses",
    "chat_completions": "chat_completions",
    "chat": "chat_completions",
    "openai-completions": "chat_completions",
    "messages": "messages",
    "anthropic": "messages",
    "anthropic-messages": "messages",
}


@dataclass(frozen=True)
class _Route:
    model: str
    endpoint: str
    protocol: str
    key: str = field(repr=False)


def _valid(test):
    if not test:
        raise ValueError("invalid scene provider")


def _model(value):
    _valid(isinstance(value, str) and _MODEL.fullmatch(value))
    return value


def _secret(value):
    _valid(isinstance(value, str) and re.fullmatch(r"[!-~]{1,4096}", value))
    return value


def _unique(pairs):
    out = dict(pairs)
    _valid(len(pairs) == len(out))
    return out


def _read(path):
    _valid(path.is_file() and path.stat().st_size <= 1048576)
    return json.loads(path.read_bytes(), object_pairs_hook=_unique)


def _custom(config):
    data = _read(Path(config))
    _valid(
        isinstance(data, dict)
        and set(data) == {"model", "protocol", "endpoint", "api_key_env"}
    )
    endpoint = data["endpoint"]
    _valid(
        isinstance(endpoint, str) and not re.search(r"[\\\s?#\x00-\x1f\x7f]", endpoint)
    )
    u = urlsplit(endpoint)
    _valid(u.hostname and u.username is None and (u.port is None or u.port > 0))
    _valid(u.scheme == "https" or (u.scheme == "http" and u.hostname in _LOOPBACK))
    name = data["api_key_env"]
    _valid(
        isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,127}", name)
    )
    return _Route(
        _model(data["model"]),
        endpoint,
        _PROTOCOLS[data["protocol"]],
        _secret(os.environ[name]),
    )


def _workbuddy(entries, ref):
    model = _model(ref)
    selected = [r for r in entries if isinstance(r, dict) and r.get("id") == model]
    _valid(len(selected) == 1)
    item = selected[0]
    url = item["url"]
    key = _secret(item["apiKey"])
    if model.startswith("gpt-") and url in (
        _OPENAI,
        _OPENAI + "/responses",
        _OPENAI + "/chat/completions",
    ):
        return _Route(model, _OPENAI + "/responses", "responses", key)
    # App-only loopback credentials cannot be reused by the workshop.
    if model.startswith("claude-") and url == "https://api.anthropic.com/v1/messages":
        return _Route(model, url, "messages", key)
    raise ValueError("unsupported WorkBuddy route")


def _routes(profile, config, fallback):
    if config is not None:
        _valid(profile is None and fallback is None)
        return [_custom(config)]
    entries = _read(Path.home() / ".workbuddy/models.json")
    _valid(isinstance(entries, list))
    route = _workbuddy(entries, profile)
    if fallback is None:
        return [route]
    _valid((profile, fallback) == ("gpt-6.3-astra", "gpt-6.2-sol"))
    backup = _workbuddy(entries, fallback)
    _valid(route.endpoint == backup.endpoint and route.key != backup.key)
    # The backup profile selects a second credential, never a different model.
    return [route, _Route(route.model, route.endpoint, route.protocol, backup.key)]


def _proxy(endpoint):
    if urlsplit(endpoint).hostname in _LOOPBACK:
        return None
    value = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
    if value:
        u = urlsplit(value)
        _valid(
            u.hostname in _LOOPBACK
            and u.scheme in ("http", "https")
            and u.username is None
            and not re.search(r"[\\\s?#]", value)
        )
    return value or None


def _payload(route, prompt, limit):
    body = {"model": route.model}
    headers = {"Authorization": "Bearer " + route.key}
    if route.protocol == "responses":
        body.update(
            input=prompt,
            store=False,
            max_output_tokens=limit,
            text={"format": {"type": "json_object"}},
        )
        if route.model.startswith("gpt-6"):
            body["reasoning"] = {"effort": "low"}
    else:
        body["messages"] = [{"role": "user", "content": prompt}]
        if route.protocol == "messages":
            headers = {"x-api-key": route.key, "anthropic-version": "2023-06-01"}
        body["max_tokens"] = limit
    return headers, body


def _usage(data):
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return {}
    out = {}
    for key, alt in (
        ("input_tokens", "prompt_tokens"),
        ("output_tokens", "completion_tokens"),
        ("total_tokens", "total_tokens"),
    ):
        v = usage.get(key, usage.get(alt))
        if type(v) is int and v >= 0:
            out[key] = v
    if {"input_tokens", "output_tokens"} <= out.keys():
        out.setdefault("total_tokens", out["input_tokens"] + out["output_tokens"])
    return out


def _answer(protocol, data):
    if protocol == "responses" and data.get("status") == "completed":
        return "".join(
            c["text"]
            for item in data["output"]
            if item["type"] == "message"
            for c in item["content"]
            if c["type"] == "output_text"
        )
    if protocol == "messages" and data.get("stop_reason") in (
        "end_turn",
        "stop_sequence",
    ):
        return "".join(c["text"] for c in data["content"] if c["type"] == "text")
    if protocol == "chat_completions":
        choices = data["choices"]
        if len(choices) == 1 and choices[0].get("finish_reason") == "stop":
            return choices[0]["message"]["content"]
    return None


def _post(client, route, prompt, max_tokens):
    headers, body = _payload(route, prompt, max_tokens)
    with client.stream("POST", route.endpoint, headers=headers, json=body) as resp:
        status = resp.status_code
        if status not in (200, 429):
            return {"status": status, "issue": "http_error"}, None
        buf = bytearray()
        for chunk in resp.iter_bytes(65536):
            buf.extend(chunk)
            if len(buf) > 1048576:
                return {"status": status, "issue": "response_too_large"}, None
    data = json.loads(buf, object_pairs_hook=_unique)
    if status == 429:
        error = data.get("error") or {}
        issue = (
            "insufficient_quota"
            if "insufficient_quota" in (error.get("code"), error.get("type"))
            else "rate_limit"
        )
        return {"status": status, "issue": issue}, None
    meta = {"status": status, "usage": _usage(data)}
    balance = data.get("balance")
    if (
        type(balance) in (int, float)
        and math.isfinite(balance)
        and data.get("currency") in ("USD", "CNY", "EUR")
    ):
        meta["balance"] = {"amount": balance, "currency": data["currency"]}
    if data.get("model") != route.model:
        return dict(meta, issue="unexpected_model"), None
    meta["actual"] = route.model
    text = _answer(route.protocol, data)
    if not isinstance(text, str) or not text.strip() or len(text.encode()) > 65536:
        return dict(meta, issue="incomplete"), None
    if len(route.key) >= 8 and route.key in text:
        return dict(meta, issue="unsafe_response"), None
    return meta, text


def generate(
    prompt: str,
    *,
    profile: str | None = None,
    config: Path | None = None,
    fallback: str | None = None,
    max_tokens: int = 2600,
) -> tuple[dict, str | None]:
    """Make one bounded request; optionally retry explicit quota failure on the same model."""
    import httpx

    try:
        _valid(
            isinstance(prompt, str) and prompt.strip() and len(prompt.encode()) <= 65536
        )
        _valid(type(max_tokens) is int and 1 <= max_tokens <= 8192)
        routes = _routes(profile, config, fallback)
        proxy = _proxy(routes[0].endpoint)
    except (ValueError, TypeError, KeyError, AttributeError, OSError, RecursionError):
        return {"issue": "invalid_configuration", "attempts": []}, None
    attempts = []
    raw = None
    begin = time.monotonic()
    for i, route in enumerate(routes):
        started = time.monotonic()
        try:
            with httpx.Client(
                timeout=120, proxy=proxy, trust_env=False, follow_redirects=False
            ) as client:
                result, raw = _post(client, route, prompt, max_tokens)
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            ValueError,
            TypeError,
            KeyError,
            AttributeError,
            OSError,
            RecursionError,
            OverflowError,
            IndexError,
        ):
            result, raw = {"issue": "transport_or_protocol"}, None
        attempts.append(
            {"route": i + 1, "elapsed": round(time.monotonic() - started, 3), **result}
        )
        if result.get("issue") != "insufficient_quota":
            break
    return {
        **result,
        "model_requested": routes[0].model,
        "protocol": routes[0].protocol,
        "attempts": attempts,
        "elapsed": round(time.monotonic() - begin, 3),
    }, raw
