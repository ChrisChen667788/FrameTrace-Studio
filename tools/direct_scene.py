"""Plan an industrial studio shot using one selected model, or replay offline."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from frametrace.production_workshop.plant_cad import features
from frametrace.scene_direction import (
    BRIEFS,
    SCHEMA,
    baseline,
    camera_only,
    inspection,
    make_prompt,
    parse,
    refine_prompt,
    validate,
)


def save(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, allow_nan=False, indent=2)
        f.write("\n")


def prepare(
    step,
    output,
    *,
    profile=None,
    config=None,
    fallback=None,
    replay=None,
    fixed=False,
    inspect=False,
    live=False,
    max_tokens=2600,
    refine=None,
    isolate=False,
    lock_camera=False,
):
    if step not in BRIEFS or not 512 <= max_tokens <= 4096:
        raise ValueError("请选择受支持的演练和 512–4096 的输出上限")
    if (
        int(profile is not None) + int(config is not None) != int(live)
        or (fallback and not profile)
        or int(live) + int(fixed) + int(inspect) + int(replay is not None) > 1
    ):
        raise ValueError("在线时显式选择一种模型配置，离线时使用基准或本地导演稿")
    if (isolate or lock_camera) and (not replay or (isolate and lock_camera)):
        raise ValueError("机位对照需提供已保存的导演稿且只能选一种模式")
    task = next(t for t in features() if t.step == step)
    text = make_prompt(step, task.example)
    if refine is not None:
        if fixed or inspect:
            raise ValueError("固定基准不能复审")

        def prior(name, limit):
            path = refine / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > limit:
                raise ValueError("复审需要本机已渲染的同题工程")
            return path.read_text(encoding="utf-8")

        try:
            if json.loads(prior("settings.json", 65536))["step"] != step:
                raise ValueError("复审工件不一致")
            text = refine_prompt(
                step,
                task.example,
                parse(prior("direction.json", 16384)),
                json.loads(prior("scene.json", 1024**2))["motion"],
            )
        except (KeyError, TypeError, RecursionError, ArithmeticError):
            raise ValueError("复审数据不完整或相机参数无效") from None
    output.mkdir(mode=0o700)
    (output / "prompt.txt").write_text(text, encoding="utf-8")
    receipt = {
        "step": step,
        "schema": SCHEMA,
        "prompt_sha256": hashlib.sha256(text.encode()).hexdigest(),
        "mode": "live"
        if live
        else "inspection"
        if inspect
        else "baseline"
        if fixed
        else "replay"
        if replay
        else "preview",
        "validated": False,
        "refined": refine is not None,
        "camera_only": isolate,
        "inspection_camera": lock_camera,
    }
    try:
        if live:
            from frametrace.scene_provider import generate

            meta, raw = generate(
                text,
                profile=profile,
                config=config,
                fallback=fallback,
                max_tokens=max_tokens,
            )
            receipt["provider"] = meta
            if not raw:
                raise ValueError("模型未返回完整方案，查看本机 run.json 的脱敏状态")
            plan = parse(raw)
            if refine is None and any(row[1] > 70 for row in plan["camera"]):
                raise ValueError("首轮机位仰角不得超出题目上限 70°")
        elif inspect:
            plan = inspection(step)
        elif fixed:
            plan = validate(baseline(step))
        elif replay:
            if (
                replay.is_symlink()
                or not replay.is_file()
                or replay.stat().st_size > 16384
            ):
                raise ValueError("只接受不超过 16 KiB 的本地导演稿文件")
            plan = parse(replay.read_text(encoding="utf-8"))
        else:
            return receipt
        if isolate:
            plan = camera_only(step, plan)
        if lock_camera:
            # Preserve the artist's light directions relative to the hero shot.
            plan["camera"] = inspection(step)["camera"]
            plan["intent"] = "统一工程机位，仅采用导入方案的影棚、材质及相对灯光。"
            plan = validate(plan)
        # Only persist allowlisted scene values, never provider envelopes or traces.
        target = output / "direction.json"
        save(target, plan)
        receipt["direction_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
        receipt["validated"] = True
        return receipt
    finally:
        save(output / "run.json", receipt)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    p.add_argument("--step", type=int, choices=sorted(BRIEFS), default=401)
    method = p.add_mutually_exclusive_group()
    method.add_argument("--baseline", action="store_true", dest="fixed")
    method.add_argument("--inspection", action="store_true", dest="inspect")
    method.add_argument("--replay", type=Path)
    method.add_argument("--live", action="store_true")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--profile")
    source.add_argument("--config", type=Path)
    p.add_argument("--fallback")
    compare = p.add_mutually_exclusive_group()
    compare.add_argument("--camera-only", action="store_true", dest="isolate")
    compare.add_argument(
        "--lock-camera",
        action="store_true",
        help="固定工程机位，对比模型的影棚、材质和灯光",
    )
    p.add_argument("--refine", type=Path)
    p.add_argument("--max-tokens", type=int, default=2600)
    try:
        print(json.dumps(prepare(**vars(p.parse_args())), ensure_ascii=False))
    except FileExistsError:
        p.exit(2, "请选择尚不存在的目录。\n")
    except (ValueError, OSError, UnicodeError) as exc:
        p.exit(2, f"导演稿未通过 · {exc}\n")


if __name__ == "__main__":
    main()
