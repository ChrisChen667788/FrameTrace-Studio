"""Pinned loopback adapters. No URL, key or command can be supplied by a browser."""

from __future__ import annotations

import http.client
import json
import os
import re
import time
from pathlib import Path

from .scene import PROVIDERS, compact, require, token

PROTOCOL = "ft-art-loopback/1"
MAX_REPLY = 9 * 1024**2


class UnconfirmedHTTP(Exception):
    """Only allowlisted, public failure codes cross the adapter boundary."""

    def __init__(self, status):
        self.status = status
        super().__init__("连接器未提供可核对的受理回执")


def _identifier(value):
    return isinstance(value, str) and re.fullmatch("[A-Za-z0-9._:-]{1,128}", value)


def settings():
    name = os.getenv("FT_ART_CONFIG")
    if not name:
        return {}
    try:
        path = Path(name)
        if not path.is_absolute() or not path.is_file() or path.stat().st_size > 16_384:
            raise ValueError
        config = json.loads(path.read_bytes())
        if type(config) is not dict or not set(config) <= set(PROVIDERS):
            raise ValueError
        for item in config.values():
            if type(item) is not dict or set(item) != {
                "port",
                "model",
                "revision",
                "maxCents",
                "timeoutS",
            }:
                raise ValueError
            for field, lo, hi in (
                ("port", 1024, 65535),
                ("maxCents", 0, 10**7),
                ("timeoutS", 1, 300),
            ):
                if type(item[field]) is not int or not lo <= item[field] <= hi:
                    raise ValueError
            if not (_identifier(item["model"]) and _identifier(item["revision"])):
                raise ValueError
        return config
    except (ValueError, OSError, RecursionError):
        raise ValueError(
            "FT_ART_CONFIG 连接器设置无效，请检查端口、模型、版本、限额与超时"
        ) from None


def estimate(root, scene, config):
    project = str(Path(root).resolve())
    providers = []
    for provider, name in PROVIDERS.items():
        item = config.get(provider, {})
        providers.append(
            {
                "id": provider,
                "name": name,
                "configured": bool(item),
                "model": item.get("model", ""),
                "revision": item.get("revision", ""),
                "maxCents": item.get("maxCents"),
            }
        )
    ready = set(config) == set(PROVIDERS)
    return {
        "contract": scene.contract,
        "ready": ready,
        "providers": providers,
        "planId": token([PROTOCOL, project, scene.contract, config]),
        "referenceSha256": scene.brief["referenceSha256"],
        "maxCents": sum(item["maxCents"] for item in config.values())
        if ready
        else None,
    }


def invoke(scene, provider, endpoint, key, after_accept):
    """One POST, no automatic retries, proxies or redirects.

    Adapters must enforce their quoted integer-fen cap before committing any
    downstream charge. A timeout or malformed receipt never authorizes resending.
    """
    require(_identifier(key), "订单号无效")
    payload = {
        "schema": PROTOCOL,
        "provider": provider,
        "model": endpoint["model"],
        "revision": endpoint["revision"],
        "maxCents": endpoint["maxCents"],
        "key": key,
        "contract": scene.contract,
        "brief": scene.brief,
        "reference": scene.source,
    }
    body = compact(payload).encode()
    deadline = time.monotonic() + endpoint["timeoutS"]
    conn = http.client.HTTPConnection(
        "127.0.0.1", endpoint["port"], timeout=endpoint["timeoutS"]
    )
    try:
        conn.request(
            "POST",
            "/v1/frame-trace/image",
            body,
            {
                "Content-Type": "application/json",
                "Idempotency-Key": key,
                "Accept": "application/json",
                "Connection": "close",
            },
        )
        sock = conn.sock
        with conn.getresponse() as res:
            # Neither overload nor rate limiting proves that an upstream order
            # was rejected before charging. Do not follow a Retry-After header.
            if res.status in (429, 503):
                raise UnconfirmedHTTP(res.status)
            require(res.status == 200, "连接器未成功返回")
            require(
                res.headers.get_content_type() == "application/json", "回执类型不符"
            )
            buf = bytearray()
            while not res.isclosed():
                remaining = deadline - time.monotonic()
                require(remaining > 0, "回执超时")
                sock.settimeout(remaining)
                block = res.read1(min(65536, MAX_REPLY + 1 - len(buf)))
                require(len(buf) + len(block) <= MAX_REPLY, "回执超出上限")
                if not block:
                    break
                buf.extend(block)
            require(res.length in (0, None), "回执不完整")
    finally:
        conn.close()
    reply = json.loads(buf)
    require(
        type(reply) is dict
        and all(
            reply.get(k) == payload[k]
            for k in ("schema", "provider", "model", "revision", "key", "contract")
        ),
        "回执与原任务不符",
    )
    receipt = reply.get("requestId")
    require(_identifier(receipt), "缺少受理回执")
    if after_accept:
        after_accept(provider, receipt)
    return receipt, reply.get("image")
