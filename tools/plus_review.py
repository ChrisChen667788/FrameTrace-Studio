"""Build/check the extension register and a portable, unsigned offline review page."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from frametrace.production_lab import core
from frametrace.production_plus import execute, registry, revision
from frametrace.production_plus.base import GROUPS
from frametrace.production_plus.flow import read_file
from frametrace.production_plus.packages import bundle, verify
from tools.lab_intake import LIMIT, blob, check_records, require, write_page

PLAN = ROOT / "docs/production-plus/版本计划.md"
SCHEMA = "frametrace.plus.observations.v1"
# Responsibilities describe who must review the original, never a fabricated reviewer.
REVIEW = (
    (
        "机械设计",
        "保留原图版本与母模，按原单位恢复尺寸，重新回读原 STEP。",
        "需带版本的受控图纸、尺寸与公差基准及独立 CAD 软件的测量记录。名义几何不能签发制造合格。",
    ),
    (
        "装配复核",
        "还原姿态、零位、配合表和原始点集，撤下派生标记。",
        "需实际装配层级、量测基准、校准记录及全程运动复验。包围体或点集不代表任意实体。",
    ),
    (
        "选矿工艺",
        "回退到同班次给矿、取样和化验表，重算各流股并撤下失效讲稿。",
        "需确认干湿基、取样点、批次和库存边界，并由工艺人员依据原始记录签认。",
    ),
    (
        "能源计量",
        "恢复表计层级、采样时钟、倍率及原始运行段，重建能量账。",
        "需计量原件、测点图、校验证明与同一工况时段。假设工况不代替现场校核。",
    ),
    (
        "工程交接",
        "恢复原始图册、通道配置与里程表，移除新加的批注图层。",
        "需现场台账、图页、点位和复测记录，逐件确认交接人和接收人。",
    ),
    (
        "剪辑师",
        "恢复旧剪辑决策、时间基和媒体映射，复开旧工程逐帧核对。",
        "需原始媒体、目标剪辑器回批结果与编辑人员的实测操作时间。",
    ),
    (
        "摄影与视效",
        "恢复相机内外参、原始轨迹和裁幅，复查首中尾帧。",
        "需镜头标定和实际项目轨迹，核验穿模、遮挡、焦平面与转场连续性。未调用 UE。",
    ),
    (
        "动效审片",
        "恢复上一轮矢量图和数据源，逐帧核对关键位置与单位。",
        "需项目原图、设备标称参数、目标播放器和审片人检查记录。",
    ),
    (
        "语言与录音",
        "还原原稿、词库与时间码，舍弃未确认的译稿。",
        "需授权音源、术语原表、译审记录和目标播出端回读。",
    ),
    (
        "声画复核",
        "以原 PCM 或原始帧重新挂接，撤销本轮处理并复查差异。",
        "需原片、原音轨、实际播放和监看记录。局部样片不能代替全片验收。",
    ),
    (
        "模型评测",
        "冻结原问集、分组与评测口径，回退图注和派生讲稿。",
        "需合法可用的问集和模型原始回包、运行配置及可独立复算的指标清单。",
    ),
    (
        "业务与内控",
        "回退到原流程版本及脱敏事件表，撤下依据未核实的结论。",
        "需受控流程、版本、岗位与事件原件，由业务负责人独立核对。",
    ),
    (
        "采购与盲评",
        "冻结匿名编号和账单对照，保留原稿，撤回无权限的候选。",
        "需三家同题同预算与用途许可、原报价及账单、匿名真人评审和揭盲记录。缺件不自动替稿。",
    ),
    (
        "渲染与部署",
        "撤销新调度，恢复旧清单、缓存和映射，复验已交付文件。",
        "需第二台物理设备和实际任务日志，核对环境、依赖、耗时、失败重试和重启接手。",
    ),
    (
        "交付审核",
        "退回上次受控交付索引，撤回不符的副本并重新登记缺件。",
        "需独立人员和原件库核对身份、范围、版本与许可，回读签发回执。此页不执行签发或发布。",
    ),
)


def text(v):
    return str(v).replace("|", "｜").replace("\n", " ")


def cycle(registry=registry, execute=execute, verify=verify, review=REVIEW):
    for number, task in registry().items():
        d = task.describe()
        role, undo, required = review[((number - 101) % 150) // 10]
        inputs = task.example
        report, files = execute(task, inputs)
        raw, pin = bundle(inputs, report, files)
        require(verify(raw, pin)["catalog_matches"], "复演目录变化")
        yield dict(
            d,
            role=role,
            rollback=undo,
            external=required,
            inputs=inputs,
            report=report,
            original={
                "inputs": core.encode(inputs).decode(),
                "outputs": core.encode(report, core.DATA_LIMIT + 256).decode(),
            },
            pin=pin,
            bundle=blob(raw),
            attachments={n: blob(b) for n, b in files.items()},
        )


def document(
    entries,
    groups=GROUPS,
    review=REVIEW,
    previous="production-lab",
    suite="production_plus",
):
    lines = [
        f"# 镜证制作实验室 · {entries[0]['step']}–{entries[-1]['step']} 逐项计划",
        "",
        f"[操作入口](README.md) · [上一批](../{previous}/版本计划.md) · [回顾与发布](../batch-review.md)",
        "",
        "以下为内部开发目标及本机样例。版本号用于排期，正式签收和生产发布另计。每满 50 项正式签收需复查历史测试、修复复测、复核公开代码及素材并回读获准的公开仓库。未满足条件时保留缺口。",
        "",
        "每项通过工作台、命令行和本机接口共享同一输入定义。样例列展示实际执行摘要，结构化结果均可下载。每组的原件、专业复核和回退要求适用于该组十项。",
        "",
    ]
    for i, group in enumerate(groups):
        cases = entries[i * 10 : i * 10 + 10]
        role, undo, required = review[i]
        module = ("plant", "studio", "ops")[i // 5]
        lines.extend(
            [
                f"## {cases[0]['step']}–{cases[-1]['step']}　{group}",
                "",
                f"**{role}**　{required}",
                "",
                f"**回退**　{undo}",
                "",
                f"[专项测试](../../tests/{suite}/test_{module}.py) · [接口和复开](../../tests/{suite}/test_extension.py)",
                "",
                "| 编号与计划版本 | 功能和目标 | 输入字段 | 样例输出与附件 | 验收条件 | 反例 |",
                "| --- | --- | --- | --- | --- | --- |",
            ]
        )
        for row in cases:
            labels = "、".join(field["label"] for field in row["fields"])
            files = "、".join(row["attachments"]) or "结构化结果"
            lines.append(
                "| "
                + " | ".join(
                    map(
                        text,
                        [
                            f"{row['step']} · {row['target']}",
                            row["title"] + "　" + row["goal"],
                            labels,
                            row["report"]["summary"] + "　" + files,
                            row["acceptance"],
                            row["negative"],
                        ],
                    )
                )
                + " |"
            )
        lines.append("")
    return "\n".join(lines)


def scope():
    require(PLAN.is_file() and not PLAN.is_symlink(), "找不到逐项计划")
    return {"catalog": revision(), "plan": core.sha(PLAN.read_bytes())}


def main(argv=None):
    return review_cli(argv, PLAN, SCHEMA, scope, registry, cycle, document)


def review_cli(argv, plan, schema, scope, registry, cycle, document):
    ap = argparse.ArgumentParser(description=__doc__)
    actions = ap.add_subparsers(dest="action", required=True)
    actions.add_parser("plan").add_argument("--check", action="store_true")
    actions.add_parser("pack").add_argument("--out", type=Path, required=True)
    actions.add_parser("inspect").add_argument("record", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.action == "inspect":
            doc = core.parse(read_file(args.record, LIMIT), LIMIT)
            status = check_records(doc, schema, scope(), registry())
        else:
            entries = list(cycle())
            body = document(entries)
            if args.action == "plan" and not args.check:
                plan.parent.mkdir(exist_ok=True)
                plan.write_text(body, encoding="utf-8")
            require(
                body == plan.read_text(encoding="utf-8"),
                "计划与注册表不一致，请重新生成并审阅",
            )
            status = {
                "scope": scope(),
                "items": len(entries),
                "groups": len({e["group"] for e in entries}),
                "attachments": sum(len(e["attachments"]) for e in entries),
                "independent_acceptance": False,
            }
            if args.action == "pack":
                status.update(
                    write_page(
                        args.out,
                        {
                            "format": schema,
                            "scope": scope(),
                            "film": "",
                            "items": entries,
                        },
                    )
                )
    except (
        KeyError,
        ValueError,
        AttributeError,
        TypeError,
        RuntimeError,
        OSError,
    ) as exc:
        print(
            str(exc)
            if isinstance(exc, ValueError)
            else "核对文件、目标位置与运行环境。请勿覆盖既有验收页。",
            file=sys.stderr,
        )
        return 2
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
