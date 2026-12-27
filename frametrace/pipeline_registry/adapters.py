"""Explicit non-billing checks only. No shells, redirects, DNS discovery or implicit retries."""

from __future__ import annotations

import os
import subprocess
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from types import MappingProxyType
from urllib.parse import urlsplit

from .guard import need


def probe_service(row):
    if row["protocol"] == "binary":
        # A project cannot pick the executable, set arguments or change the search path.
        name = row["id"]
        need(name in {"ffprobe", "ffmpeg"}, "本机探测只支持 FFmpeg 与 FFprobe")
        paths = [
            Path(folder) / name
            for folder in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")
        ]
        path = next(
            (exe for exe in paths if exe.is_file() and os.access(exe, os.X_OK)), None
        )
        if not path:
            return {"kind": "binary", "reachable": False}
        try:
            proc = subprocess.run(
                [str(path), "-version"],
                shell=False,
                cwd=path.parent,
                env={"PATH": "/usr/bin:/bin"},
                timeout=3,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return {"kind": "binary", "reachable": False}
        return {"kind": "binary", "reachable": proc.returncode == 0}
    need(
        row["zone"] in ("machine", "lan") and row["protocol"] == "http",
        "仅支持已登记的本机或内网 HTTP 探测",
    )
    parts = urlsplit(row["address"])
    kind = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    connection = kind(parts.hostname, parts.port, timeout=min(3, row["timeout_s"]))
    try:
        connection.request("HEAD", parts.path, headers={"Connection": "close"})
        with connection.getresponse() as response:
            return {
                "kind": "http_head",
                "status": response.status,
                "reachable": 200 <= response.status < 300,
            }
    except (OSError, HTTPException):
        return {"kind": "http_head", "reachable": False}
    finally:
        connection.close()


class ReadOnlyBroker:
    """Backend-only mount. A receipt or an error never carries credential values."""

    def __init__(self, grants):
        self._grants = MappingProxyType(dict(grants))

    def mount(self, pid, stage, row):
        ref = row["auth_ref"]
        if ref is None:
            return MappingProxyType({})
        key = (pid, stage, row["id"], row["version"], row["address"], ref)
        value = self._grants.get(key)
        need(
            type(value) is str and 0 < len(value) <= 4096 and value.isprintable(),
            "缺少此工程、工序及端点的凭据许可",
        )
        return MappingProxyType({"Authorization": "Bearer " + value})
