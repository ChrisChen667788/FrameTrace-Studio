"""Portable, unsigned field worksheets for 401–550. No access to the operator's projects."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from frametrace.production_lab import core
from frametrace.production_workshop import execute, registry, revision
from frametrace.production_workshop.base import GROUPS
from frametrace.production_workshop.packages import verify
from tools import plus_review

PLAN = ROOT / "docs/production-workshop/版本计划.md"
SCHEMA = "frametrace.workshop.observations.v1"
REVIEW = (
    (
        "机械设计",
        "保留原图和尺寸基线，撤回本次标称实体与预览件。",
        "用另一套 CAD 打开 STEP，以图号、原公差、单位和基准面复测，现场核对关键孔位。没有制造认证。",
    ),
    (
        "装配量测",
        "恢复原始测量点和基准图层，对比改前 DXF。",
        "核对量具校准、测量条件与实际装配偏差。计算值不构成整机合格判定。",
    ),
    (
        "选矿工艺",
        "找回本班次取样记录、湿基和干基定义，作废旧图与字幕。",
        "取回给矿、循环水和化验原件，核查采样时点及回水封顶条件，独立复算各流股。",
    ),
    (
        "能源计量",
        "恢复测点图、时间范围和单位表，移除演练参数。",
        "由专业人员检查计量原件、适用工况及假设，特别区分热功率、轴功率和端电量。",
    ),
    (
        "设备检修",
        "恢复原始事件序列与设备边界，撤回派生建议。",
        "核查工单原件、重复告警、停运时长和统计周期，演练不产生现场操作指令。",
    ),
    (
        "剪辑师",
        "恢复源文件关联、入出点和时间基，保留原剪辑工程。",
        "在目标剪辑器实际导入，逐帧核对切点及素材对应，登记丢失项和接手耗时。",
    ),
    (
        "摄影师",
        "保留原始关键帧、相机坐标系和裁幅，撤回新轨道。",
        "在实际场景检查真实尺度、路径连续性、遮挡和镜头姿态。机位平移交接不含跟焦和姿态还原。",
    ),
    (
        "动效师",
        "还原参数与时长，回放原过程图和新版本首中尾帧。",
        "对照设备和原图复核方向、量纲、节拍及字幕安全区，抽查目标设备及播放器。",
    ),
    (
        "语言审校",
        "恢复术语表、原声和原始时码，按需撤销逐句改动。",
        "逐句试听授权音轨，检查专名、换行、时序和译文含义，保留语言审校记录。",
    ),
    (
        "声画工程",
        "重新挂接原始 PCM 和帧原件，保留取样区间及位置。",
        "在目标播放环境回查原始信号和处理后输出，保存问题帧与实测依据，局部不外推到全片。",
    ),
    (
        "知识审校",
        "冻结原文、问集和检索结果，回到上一轮指标。",
        "取得合法原始资料和真实回包，分别核对逐字匹配、含义及答案质量，不能自动判定语义正确。",
    ),
    (
        "运营分析",
        "还原到件表、人员配置、日历和时间边界。",
        "对齐真实到件与处理记录，按工位复算窗口完成量和积压，保留异常与等待原因。",
    ),
    (
        "匿名评审",
        "封存原图、许可及席位回票，撤回待决候选。",
        "三家同题同预算，核验原图、席位、用途和授权；缺项、平局或争议保留人工复核。",
    ),
    (
        "制作管理",
        "回退到旧素材、报价和渲染资源表，取消未批的资源调整。",
        "核对代理与原片字节数、实际调度日志、真实报价和账单，演算不代表实际费用。",
    ),
    (
        "交付复核",
        "保留上一个完整可复开交付包，撤销变更索引。",
        "核对项目身份、原件、摘要与受众，独立人员异机复开并另行签收。本工具不代签。",
    ),
)


def cycle():
    return plus_review.cycle(registry, execute, verify, REVIEW)


def document(entries):
    return plus_review.document(
        entries, GROUPS, REVIEW, "production-plus", "production_workshop"
    )


def scope():
    if PLAN.is_symlink() or not PLAN.is_file():
        raise ValueError("工坊计划缺失")
    return {"catalog": revision(), "plan": core.sha(PLAN.read_bytes())}


def main(argv=None):
    return plus_review.review_cli(argv, PLAN, SCHEMA, scope, registry, cycle, document)


if __name__ == "__main__":
    raise SystemExit(main())
