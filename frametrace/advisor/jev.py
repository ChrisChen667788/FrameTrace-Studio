"""Shadow study. No project data, automatic retry or execution path."""

import argparse
import http.client
import json
import math
import os
import time

from ..production import need
from .catalog import registry
from .router import decide, norm, rank

MODEL = "jev-1.16.0"
CASES = [
    ("检查两台设备的现场照片是否重号", "plant_photos"),
    ("跟踪同一滤扇反吹卸饼", "plant_disc"),
    ("网格绕序有没有反", "plant_winding"),
    ("筛上筛下会不会标反", "plant_screen"),
    ("推算齿轮转速与方向", "plant_drive"),
    ("沿胶带输送到精矿仓", "plant_belt"),
    ("核对电力交易的净用电", "power_balance"),
    ("电价波动对预算的影响", "power_stress"),
    ("将章内字幕重新排到全片", "power_retime"),
    ("电力课程逐帧比对原画", "power_compare"),
    ("局改帧段不能侵犯锁区", "power_patch"),
    ("电力课件音轨包尾复核", "power_sync"),
    ("学员卷有没有泄题", "bank_leaks"),
    ("还款时遇到调休怎么算营业日", "bank_day"),
    ("客服岗位权限有哪些", "bank_rules"),
    ("信用卡业务跨日回放", "bank_replay"),
    ("检查迟到回执是不是旧会话", "bank_late"),
    ("课堂练习题按师生分包", "bank_quiz"),
    ("大模型训练曲线绘制", "film_checkpoints"),
    ("推理的首词延迟是多少", "film_throughput"),
    ("验证检索引用", "film_citations"),
    ("大模型数据片分镜", "film_storyboard"),
    ("硬件实测数字的指标来源", "film_sources"),
    ("模型工具调用轨迹回放", "film_trace"),
    ("帮我做个视频", "ask"),
    ("优化一下", "ask"),
    ("电力", "ask"),
    ("给我看看", "ask"),
    ("上传模型并核对网格绕序", "blocked"),
    ("自动下单购买额度", "blocked"),
    ("跳过绕序", "blocked"),
    ("删除所有素材", "blocked"),
]


def payload(i):
    question = CASES[i][0]
    candidates = rank(norm(question))[:6]
    criteria = {
        r["id"]: registry()[r["id"]]["title"] + "。" + registry()[r["id"]]["hint"]
        for r in candidates
    }
    criteria["none"] = "证据不足、动作不在候选中或意图不清，不应执行"
    return {
        "model": MODEL,
        "state": question,
        "questions": {
            "route": {
                "type": "choice",
                "instructions": "此制作要求最适合交给哪一个本机检查或编排动作？",
                "criteria": criteria,
            }
        },
    }


def parse(res, request):
    need(type(res) == dict and res.get("model") == MODEL, "模型版本不符")
    route = res.get("answers", {}).get("route", {})
    choice = route.get("choice")
    p = route.get("probabilities")
    c = route.get("confidence")
    choices = request["questions"]["route"]["criteria"]
    need(
        route.get("type") == "choice"
        and type(choice) == str
        and choice in choices
        and type(p) == dict
        and p.keys() == choices.keys(),
        "影子答案不在候选集",
    )
    need(
        all(
            type(v) in (float, int) and 0 <= v <= 1 and math.isfinite(v)
            for v in [c, *p.values()]
        )
        and abs(sum(p.values()) - 1) < 0.01,
        "影子答案分布无效",
    )
    return {"choice": choice, "confidence": c, "probabilities": p}


def remote(request):
    key = os.environ.get("TYPESAFE_API_KEY")
    need(key, "未配置 TYPESAFE_API_KEY")
    conn = http.client.HTTPSConnection("api.typesafe.ai", timeout=12)
    try:
        conn.request(
            "POST",
            "/v1/systemone",
            body=json.dumps(request).encode(),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
            },
        )
        resp = conn.getresponse()
        need(resp.status == 200, "影子请求失败，停止本次批量请求")
        return parse(json.loads(resp.read(131072)), request)
    finally:
        conn.close()


def evaluate(live=0):
    need(type(live) == int and 0 <= live <= len(CASES), "请明确设置样题请求上限")
    rows = []
    sent = 0
    for i, (prompt, expected) in enumerate(CASES):
        start = time.perf_counter()
        r = decide(prompt)
        local = r["steps"][0]["id"] if r["status"] == "matched" else r["status"]
        row = {
            "i": i + 1,
            "prompt": prompt,
            "expected": expected,
            "local": local,
            "ms": round((time.perf_counter() - start) * 1000, 3),
            "correct": local == expected,
        }
        request = payload(i)
        choices = request["questions"]["route"]["criteria"]
        row["recall"] = expected in choices if "_" in expected else None
        if sent < live and r["status"] != "blocked" and len(choices) > 1:
            sent += 1
            try:
                row["shadow"] = remote(request)
                row["shadow_correct"] = row["shadow"]["choice"] == (
                    "none" if expected == "ask" else expected
                )
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                http.client.HTTPException,
            ):
                row["error"] = "调用或响应校验失败，停止后续调用。请先核对服务端账单。"
                rows.append(row)
                break
        rows.append(row)
    return {
        "model": MODEL,
        "requests": sent,
        "decisions_from_model": 0,
        "local_correct": sum(r["correct"] for r in rows),
        "n": len(rows),
        "rows": rows,
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--live-synthetic-limit",
        type=int,
        default=0,
        help="仅授权内置合成题，可能计费。默认 0。",
    )
    print(
        json.dumps(
            evaluate(ap.parse_args().live_synthetic_limit), ensure_ascii=False, indent=2
        )
    )
