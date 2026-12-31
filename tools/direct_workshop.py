"""Explicit, bounded WorkBuddy Responses pilot for public workshop examples."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from frametrace.workshop_direction import (
    SITUATIONS,
    compile_episode,
    episode_prompt,
    review_notes,
    sample,
)

MODEL = "gpt-6.3-astra"
ENDPOINT = "https://api.openai.com/v1/responses"
URLS = {
    "https://api.openai.com/v1",
    ENDPOINT,
    "https://api.openai.com/v1/chat/completions",
}


def selected(profiles, selector):
    matches = [
        entry
        for entry in profiles
        if isinstance(entry, dict)
        and entry.get("id") == selector
        and entry.get("url") in URLS
    ]
    if len(matches) != 1:
        raise ValueError("WorkBuddy 同名线路不存在或选择不唯一")
    key = matches[0].get("apiKey")
    if not isinstance(key, str) or not re.fullmatch(r"sk-[a-zA-Z0-9_.-]+", key):
        raise ValueError("线路缺少可用的本地配置")
    return key


def request(client, key, text):
    r = client.post(
        ENDPOINT,
        headers={"Authorization": "Bearer " + key},
        json={
            "model": MODEL,
            "input": text,
            "store": False,
            "max_output_tokens": 2400,
            "reasoning": {"effort": "low"},
            "text": {"format": {"type": "json_object"}},
        },
    )
    if r.status_code != 200:
        code = "http_error"
        if r.status_code == 429:
            try:
                error = r.json()["error"]
                code = (
                    "insufficient_quota"
                    if "insufficient_quota" in (error.get("code"), error.get("type"))
                    else "rate_limit"
                )
            except (ValueError, KeyError, AttributeError, TypeError):
                code = "unclassified"
        return {"status": r.status_code, "issue": code}, None
    z = r.json()
    if (
        not isinstance(z, dict)
        or z.get("model") != MODEL
        or z.get("status") != "completed"
    ):
        return {"status": 200, "issue": "unexpected_model_or_incomplete"}, None
    data = "".join(
        s["text"]
        for m in z["output"]
        if m["type"] == "message"
        for s in m["content"]
        if s["type"] == "output_text"
    )
    usage = {
        k: v
        for k, v in (z.get("usage") or {}).items()
        if k in ("input_tokens", "output_tokens", "total_tokens")
        and type(v) == int
        and v >= 0
    }
    return {"status": 200, "actual": MODEL, "usage": usage}, data


def run(client, keys, text):
    import httpx

    log = []
    for i, key in enumerate(keys):
        start = time.monotonic()
        try:
            status, raw = request(client, key, text)
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            OSError,
            RecursionError,
        ):
            # Neither exception text, authorization headers nor provider error bodies belong in a run report.
            status, raw = {"issue": "transport_or_protocol"}, None
        log.append(
            {"route": i + 1, "elapsed": round(time.monotonic() - start, 3), **status}
        )
        if status.get("issue") != "insufficient_quota":
            return log, raw
    return log, None


def write(folder, name, obj):
    with (folder / name).open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    method = parser.add_mutually_exclusive_group()
    method.add_argument(
        "--live", action="store_true", help="显式发起整片推理，仅使用内置教学数据"
    )
    method.add_argument("--replay", type=Path, help="离线复算已保存的导演稿")
    parser.add_argument(
        "--profile",
        action="append",
        default=[],
        help="指定 WorkBuddy 配置的模型 ID，最多两条。只在额度不足时换线",
    )
    args = parser.parse_args()
    if (args.live and not 1 <= len(args.profile) <= 2) or (
        not args.live and args.profile
    ):
        parser.error("在线运行需要显式指定一至两条线路，离线运行不使用配置")
    examples = [sample(step) for step in SITUATIONS]
    records = [record for record, _ in examples]
    text = episode_prompt(records)
    meta = {
        "model_requested": MODEL,
        "mode": "live" if args.live else "replay" if args.replay else "preview",
        "source": {r["step"]: h for r, h in examples},
        "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    folder = args.output
    if os.path.lexists(folder):
        raise SystemExit("请选择不存在的新输出目录。")
    folder.mkdir(mode=0o700)
    (folder / "prompt.txt").write_text(text, encoding="utf-8")
    raw = None
    if args.live:
        import httpx

        try:
            entries = json.loads((Path.home() / ".workbuddy/models.json").read_bytes())
            keys = [selected(entries, ref) for ref in args.profile]
            if len(set(keys)) != len(keys):
                raise ValueError("重复线路")
            proxy = os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy")
            if proxy and urlsplit(proxy).hostname not in (
                "127.0.0.1",
                "::1",
                "localhost",
            ):
                raise ValueError("不使用未知代理")
            with httpx.Client(
                timeout=120, proxy=proxy, trust_env=False, follow_redirects=False
            ) as http:
                meta["attempts"], raw = run(http, keys, text)
        except (
            httpx.HTTPError,
            ValueError,
            TypeError,
            AttributeError,
            KeyError,
            OSError,
            RecursionError,
        ):
            raise SystemExit("无法使用指定本机配置，请核对线路和本机代理。") from None
        write(folder, "run.json", meta)
        if not raw:
            raise SystemExit("未取得指定模型的完整导演稿，已记录脱敏状态。")
    elif args.replay:
        if args.replay.stat().st_size > 65536:
            raise SystemExit("导演稿过大")
        raw = args.replay.read_text(encoding="utf-8")
    if not args.live:
        write(folder, "run.json", meta)
    if raw is not None:
        try:
            video = compile_episode(records, raw)
        except (ValueError, TypeError, RecursionError):
            raise SystemExit("导演稿未通过数据核对，不生成影片。") from None
        write(folder, "directions.json", json.loads(raw))
        write(folder, "validated.json", video)
        write(folder, "review.json", review_notes(video))
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    main()
