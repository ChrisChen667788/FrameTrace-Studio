"""Versioned capability catalogue. URLs and credential names never enter projects."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from .guard import clean, need, normalized

ACE = "ace-music-v1-flash-bf16"
ART = ("codex", "seedream", "minimax")
STEPS = {
    "route": ("任务分流", "application/json", "builtin"),
    "research": ("调研", "text/plain", "builtin"),
    "script": ("脚本", "text/markdown", "builtin"),
    "still": ("静帧同题择优", "image/png", ""),
    "prop": ("配景模型", "model/gltf-binary", "library"),
    "geometry": ("工程几何", "model/step", "builtin"),
    "camera": ("机位", "application/json", "builtin"),
    "render": ("渲染", "image/png", "blender"),
    "motion": ("局部动态", "video/mp4", "library"),
    "graphics": ("技术动效", "image/svg+xml", "builtin"),
    "voice": ("配音", "audio/wav", "speech"),
    "music": ("配乐", "audio/wav", ""),
    "mix": ("合成", "video/mp4", "builtin"),
    "qc": ("质检", "application/json", "builtin"),
    "handoff": ("交接", "application/zip", "builtin"),
    "whole": ("整片托管", "video/mp4", ""),
}
PROFILES = {
    "desktop": {"machine"},
    "intranet": {"machine", "lan"},
    "hybrid": {"machine", "lan", "external"},
}
TRUSTED = {"route", "geometry", "camera", "mix", "qc", "handoff"}
RESTRICTIONS = {"no_network", "no_object_change", "no_voice", "no_external", "no_music"}
ID = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_:./-]{0,119}")
VERSIONS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
LOCAL = {"builtin", "library", "speech", "blender", "ffmpeg", "ffprobe", *ART}
ALIAS = {
    "codex image": "codex",
    "codex_image": "codex",
    "codex": "codex",
    "seedream": "seedream",
    "mini max": "minimax",
    "minimax": "minimax",
}
PRIVATE = [
    ipaddress.ip_network(n)
    for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
]


def label(x):
    return isinstance(x, str) and ID.fullmatch(x)


def art_id(x):
    result = ALIAS.get(normalized(x))
    need(result in ART, "未登记的美术渠道")
    return result


def location(address, zone, protocol):
    need(
        type(address) is str
        and 0 < len(address) <= 512
        and not re.search(r"[\s\\?#%@]", address),
        "地址不能携带令牌、参数或片段",
    )
    if protocol in ("builtin", "import", "binary"):
        need(
            zone == "machine" and (address in LOCAL or address == ACE),
            "本机程序须来自已审查的程序目录",
        )
        return address
    need(protocol in ("http", "rpc", "job", "sse"), "不支持此协议")
    try:
        u = urlsplit(address)
        host = u.hostname
        port = u.port
    except ValueError:
        raise ValueError("服务地址无效") from None
    need(
        host
        and u.scheme in ("http", "https")
        and port != 0
        and ".." not in u.path.split("/")
        and all(c.isprintable() for c in address),
        "服务地址无效",
    )
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if zone == "machine":
        need(ip and ip.is_loopback, "本机接口仅接受回环 IP")
    elif zone == "lan":
        need(ip and any(ip in n for n in PRIVATE), "内网接口须为明确的私有 IP")
    else:
        need(zone == "external" and u.scheme == "https", "外部接口仅接受 HTTPS")
        if ip is not None:
            need(ip.is_global and not ip.is_multicast, "外部接口须为公开地址")
        else:
            need(
                re.fullmatch(r"(?:[a-z0-9][a-z0-9-]*\.)+[a-z][a-z0-9-]*", host)
                and not host.endswith((".localhost", ".local")),
                "外部域名无效",
            )
    netloc = "[" + host + "]" if ":" in host else host
    if port and port != (443 if u.scheme == "https" else 80):
        netloc += ":" + str(port)
    return u.scheme + "://" + netloc + (u.path or "/")


def local_defaults():
    entries = []
    for key, title, protocol, stages in [
        (
            "builtin",
            "镜证内置",
            "builtin",
            [
                "route",
                "research",
                "script",
                "geometry",
                "camera",
                "graphics",
                "mix",
                "qc",
                "handoff",
            ],
        ),
        ("blender", "Blender", "binary", ["prop", "camera", "motion", "render"]),
        ("speech", "本机语音", "builtin", ["voice"]),
        ("library", "授权素材", "import", ["prop", "voice", "music", "motion"]),
        (ACE, "ACE Music v1 Flash BF16", "binary", ["music"]),
        ("ffprobe", "FFprobe", "binary", ["qc"]),
        ("ffmpeg", "FFmpeg", "binary", ["mix"]),
        ("codex", "Codex Image", "import", ["still"]),
        ("seedream", "Seedream", "import", ["still"]),
        ("minimax", "MiniMax", "import", ["still"]),
    ]:
        entries.append(
            endpoint(
                dict(
                    id=key,
                    label=title,
                    protocol=protocol,
                    zone="machine",
                    address=key,
                    model=key,
                    version="mlx-bf16-v1" if key == ACE else "local-v1",
                    timeout_s=1200 if key == ACE else 60,
                    steps=stages,
                    **({"provider": key} if key in ART else {}),
                ),
                built_in=True,
            )
        )
    return entries


def endpoint(row, *, built_in=False):
    keys = {"id", "label", "protocol", "zone", "address", "model", "version", "steps"}
    optional = {
        "auth_ref",
        "provider",
        "timeout_s",
        "timeout_ms",
        "max_inflight",
        "enabled",
    }
    need(
        type(row) is dict and keys <= set(row) <= keys | optional,
        "执行端字段缺失或未登记",
    )
    clean(row, 8192)
    ident = row["id"]
    need(label(ident) and (built_in or ident not in LOCAL), "执行端 ID 重复或无效")
    name = row["label"]
    need(
        isinstance(name, str)
        and 1 <= len(name.strip()) <= 64
        and name.isprintable()
        and "://" not in name,
        "显示名称无效",
    )
    for key, regex in [("model", MODEL), ("version", VERSIONS)]:
        need(
            type(row[key]) is str
            and regex.fullmatch(row[key])
            and ".." not in row[key],
            "模型或版本无效",
        )
    steps = row["steps"]
    need(
        type(steps) is list
        and steps
        and all(type(s) is str and s in STEPS for s in steps)
        and len(steps) == len(set(steps)),
        "能力缺失、重复或未登记",
    )
    zone = row["zone"]
    protocol = row["protocol"]
    need(
        zone in ("machine", "lan", "external") and type(protocol) is str,
        "服务区域或协议无效",
    )
    need(
        zone != "external" or not TRUSTED.intersection(steps),
        "可信裁决工序不能使用外部服务",
    )
    if not built_in:
        need(
            protocol not in ("builtin", "import", "binary"),
            "本机程序安装须通过受信目录",
        )
    if "still" in steps:
        need("provider" in row and len(steps) == 1, "美术端点须注明一家渠道")
    else:
        need("provider" not in row, "普通工序不可指定美术渠道")
    ref = row.get("auth_ref")
    need(
        ref is None
        or (type(ref) is str and re.fullmatch(r"broker\.[a-z][a-z0-9_.-]{0,47}", ref)),
        "请使用只读凭据引用",
    )
    need(zone != "external" or ref, "外部服务须指定只读凭据引用")
    need(not ("timeout_ms" in row and "timeout_s" in row), "超时单位只能指定一种")
    timeout = row.get("timeout_ms")
    if "timeout_ms" in row:
        need(type(timeout) is int and timeout % 1000 == 0, "超时须为整秒")
        timeout //= 1000
    else:
        timeout = row.get("timeout_s", 60)
    parallel = row.get("max_inflight", 1)
    need(
        type(timeout) is int
        and 1 <= timeout <= 86400
        and type(parallel) is int
        and 1 <= parallel <= 64,
        "超时或并发超出范围",
    )
    enabled = row.get("enabled", True)
    need(type(enabled) is bool, "启用状态无效")
    return {
        **{k: row[k] for k in keys},
        "steps": sorted(steps),
        "enabled": enabled,
        "address": location(row["address"], zone, protocol),
        "auth_ref": ref,
        "timeout_s": timeout,
        "max_inflight": parallel,
        **({"provider": art_id(row["provider"])} if "still" in steps else {}),
    }


def capabilities():
    return [
        {"id": step, "title": title, "media": media}
        for step, (title, media, _) in STEPS.items()
    ]


def probe_kind(record):
    if record.get("binding_conflict"):
        return None
    if record["protocol"] == "binary" and record["id"] in {"ffmpeg", "ffprobe"}:
        return "binary"
    if record["protocol"] == "http" and record["zone"] in {"machine", "lan"}:
        return "http_head"
    return None


def public(record):
    return {
        **{k: v for k, v in record.items() if k not in ("address", "auth_ref")},
        "source": "builtin"
        if record["protocol"] in ("binary", "builtin", "import")
        else "admin",
        "media": list(dict.fromkeys(STEPS[s][1] for s in record["steps"])),
        "probe": probe_kind(record),
    }
