"""Read system voice catalogs only. No synthesis, cloning, secret persistence or redirects."""

import argparse
import getpass
import http.client
import json
import os
import ssl
import sys
from pathlib import Path

from frametrace.cg_cast import plan
from frametrace.cg_reel import exclusive_file
from frametrace.cg_render import checked_volume, digest, read

CATALOG = {
    "minimax": ("MINIMAX_API_KEY", "api.minimaxi.com", "POST", "/v1/get_voice"),
    "moss_api": ("MOSS_API_KEY", "api.moss.cn", "GET", "/v1/audio/voices/public"),
}


def inventory(reel):
    lines = []
    for n in range(1, 13):
        folder = reel / f"{n:02d}"
        t = read(folder / "plan.json")
        text = folder / "spoken.txt"
        if (
            folder.is_symlink()
            or text.is_symlink()
            or t != plan(t["brief"])
            or t["subject"]["cue"] != f"review-{n}"
            or t["subject"]["spoken"] != text.read_text()
            or t["brief"]["use"] != "internal"
        ):
            raise ValueError("台词与同稿计划不符")
        lines.append(t)
    spoken = "".join(row["subject"]["spoken"] for row in lines)
    if any(not ("一" <= ch <= "鿿" or ch in "，。、；：“”？！……— ") for ch in spoken):
        raise ValueError("超出本次普通话计价范围")
    if any(x["brief"]["options"]["minimax"]["model"] != "speech-2.8-hd" for x in lines):
        raise ValueError("未对该档定价")
    chars = sum(2 if "一" <= ch <= "鿿" else 1 for ch in spoken)
    return {
        "scripts": len(lines),
        "characters": len(spoken),
        "subject_hash": digest(lines),
        "minimax_billable_estimate": chars,
        "minimax_cny_estimate": round(chars * 3.5 / 10000, 6),
        "estimated_only": True,
        "plan_cap_fen": sum(x["brief"]["budget_fen"] for x in lines),
        "issued": 0,
        "eligible": False,
        "signed_off": False,
    }


def catalog(provider, key):
    _, host, method, path = CATALOG[provider]
    if (
        not key
        or not key.isascii()
        or not key.isprintable()
        or any(c.isspace() for c in key)
    ):
        raise ValueError("需要可用的专属配置")
    conn = http.client.HTTPSConnection(
        host, timeout=25, context=ssl.create_default_context()
    )
    try:
        body = b'{"voice_type":"system"}' if provider == "minimax" else None
        conn.request(
            method,
            path,
            body=body,
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
            },
        )
        r = conn.getresponse()
        if r.status != 200:
            raise ValueError("目录查询未通过")
        raw = r.read(4000001)
        if len(raw) > 4000000:
            raise ValueError("超出目录限制")
        obj = json.loads(raw)
        if provider == "minimax":
            if obj.get("base_resp", {}).get("status_code") != 0:
                raise ValueError("服务未就绪")
            rows = obj["system_voice"]
            name = "voice_id"
        else:
            rows = obj["data"]
            name = "id"
        if type(rows) != list or not rows:
            raise ValueError("目录为空")
        ids = [v[name] for v in rows]
        if not all(type(v) == str and 0 < len(v) <= 240 for v in ids):
            raise ValueError("目录不可用")
        return {
            "provider": provider,
            "catalog_size_observed": len(ids),
            "catalog_sha": digest(sorted(ids)),
            "voice_present": "male-qn-qingse" in ids if provider == "minimax" else None,
            "public_catalog_only": True,
            "synthesis_verified": False,
        }
    finally:
        conn.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("reel", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--provider", choices=list(CATALOG))
    p.add_argument("--prompt", action="store_true")
    args = p.parse_args()
    home = checked_volume()
    if (
        not home
        or any(
            x.resolve() != x or home / "projects" not in x.parents
            for x in (args.reel, args.out)
        )
        or args.out.exists()
    ):
        p.error("指定已核对的本地稿件与全新输出路径")
    report = inventory(args.reel)
    if args.provider:
        env, host, _, _ = CATALOG[args.provider]
        if args.prompt:
            if not sys.stdin.isatty() or not sys.stderr.isatty():
                p.error("需要交互终端")
            key = getpass.getpass(f"{host} · {env}（仅用于查询目录，不保存） ")
        else:
            key = os.getenv(env)
        if not key:
            p.error("没有对应的接口配置")
        try:
            report["check"] = catalog(args.provider, key)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            http.client.HTTPException,
        ):
            p.error("未通过目录核验，未保存任何服务响应")
    exclusive_file(args.out, json.dumps(report, indent=2).encode())
    print("已完成同稿预检，未提交合成任务。")


if __name__ == "__main__":
    main()
