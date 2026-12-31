"""Render the 101–250 planning register from local production lab examples."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from html import escape
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from frametrace.production_lab.core import GROUPS, Feature, execute, registry

PLAN = ROOT / "docs" / "production-lab" / "版本计划.md"
FAMILIES = ("industry", "post", "delivery")
KINDS = {
    str: "文本",
    list: "数组",
    dict: "对象",
    bool: "布尔",
    int: "数值",
    float: "数值",
}


@dataclass(frozen=True)
class Review:
    test: str
    undo: str
    pending: str


# Each row describes work outside the pure Feature.run contract.
REVIEWS = {
    "图纸与物料": Review(
        "test_104_shared_subassembly_order_independent",
        "取消本轮采购表和排样，恢复上次签准的图纸与 BOM 组合。按受影响零件重新核对用量。",
        "制图员对多视图原件、修订通知和测量记录逐条核对，采购方独立复算共享子装配与切损。",
    ),
    "零件与制图": Review(
        "test_nominal_solid_readback_and_editable_files",
        "隔离整组 STEP、GLB、图纸与参数，换回同一修订的全套文件。禁止混用两次出图。",
        "第二台设备重开并修改参数、材质和贴图，记录接手时长。工程人员另查尺寸、公差、加工余量与可制造性。",
    ),
    "装配与运动": Review(
        "test_124_continuous_crossing_between_frames_and_tangent",
        "恢复上版装配树、局部坐标和动画关键帧，废止由新坐标派生的标注与预览。",
        "在真实异构装配上独立核对相位、接触与运动极限。平移盒体相交不能证明旋转异形实体全程无干涉。",
    ),
    "矿物加工": Review(
        "test_134_mass_closure_cannot_hide_grade_error",
        "恢复同一班次的原始化验表和流量数据，撤回相关流向图及引用异常读数的讲稿。",
        "工艺人员按同一干湿基、样品批次和时间边界复核实测记录，分别签认固液相、组分和库存变化。",
    ),
    "电力与设备": Review(
        "test_150_source_trace_excluded_from_subtitle",
        "恢复原计量倍率、时段和停机记录，重新生成受影响的读数及出处表，旧字幕同步下线。",
        "计量与设备人员对照原始表底、实际价段、厂用电口径和设备曲线。逐句检查旁白有无把模型估算当成实测。",
    ),
    "时间线精剪": Review(
        "test_edl_and_otio_share_source_timing",
        "保留原片和卷号，切回上次剪辑表，再按源入点检查素材重连、锁轨和片尾时长。",
        "剪辑师将交换文件导入目标软件，复核真实长片的丢帧口径、转场余量、声画切点和交接耗时。",
    ),
    "三维运镜": Review(
        "test_camera_world_axes_and_orthogonality",
        "恢复原相机、坐标系与焦距曲线，废止受影响的投影标记和渲染缓存。",
        "异机导入并对照标定板和实景运动。UE 仅保留坐标导出，尚待另行授权后核验引擎回放与遮挡。",
    ),
    "图形与动效": Review(
        "test_graphics_conserve_values_and_time",
        "恢复旧版图层、标尺和图例，在原分辨率重新合成受改动的镜头。",
        "在真实成片和目标终端上核对字体回退、动效兼容、字幕遮挡、引线交叉与色觉可辨性。",
    ),
    "配音与字幕": Review(
        "test_pronunciation_pickup_and_delivery",
        "撤销送读稿和补录表，恢复同一版的术语表、原声及字幕时间码，保留译审意见。",
        "母语审听人员逐句核对术语、多音字、单位和双语对齐。真实音源、授权、模型补录与终端回放另验。",
    ),
    "混音与质检": Review(
        "test_audio_windows_and_gain",
        "旁路本次处理，重连获准的原始分轨和上版增益表，撤回派生预混。",
        "用许可原件核对配乐用量，按交付规范测整片响度与真峰值，并在多种设备盲听。诊断脉冲不能替代听审。",
    ),
    "指标溯源": Review(
        "test_unrounded_provenance_and_formula_neutralization",
        "退回已确认的来源页和原始读数，废止受影响的排名、图注、讲稿与截帧。",
        "来源持有人按原始统计范围、时间窗口及底表复算，审片人核对每处引文、图表和口播。",
    ),
    "流程与数据": Review(
        "test_usage_date_and_reassigned_author",
        "撤回错误培训副本和权限建议，切回当时生效的制度版本，保留异常访问的审计记录。",
        "在获准的隔离环境核验真实身份、租户隔离、脱敏、冻结与留存规则，由业务负责人验收容量推演。",
    ),
    "同题评审": Review(
        "test_ineligibility_disagreement_ties_and_anonymous_output",
        "恢复原稿，冻结争议批次，撤回同场景的错误反馈。受理状态未知时只查单，禁止重投。",
        "独立核验三方原始报价、匿名评委、足尺图、许可和扣退流水。真实同题盲评及与火山的对照仍待组织。",
    ),
    "编排与迁移": Review(
        "test_shard_boundary_exactly_once_and_full_order",
        "停止采纳新排程，恢复原节点、插件版本和缓存引用，依帧区间核对缺件后再安排重算。",
        "在空白异机离线复开，验证真实插件迁移与回退、跨节点渲染、分段中断恢复和重组画面。",
    ),
    "交付与追溯": Review(
        "test_fingerprint_and_no_artificial_checkoff",
        "冻结出件，按接收清单撤回错误副本并登记回执，确认许可仍有效后再启用旧版。",
        "原件保管人、接收人和独立审核人分别核实清单、撤回回执和授权。三方社区实际发布与回读需另行核验。",
    ),
}


INTRO = """# 镜证制作实验室 · 第 101–250 项逐版计划

[实验室入口](README.md) · [基础工序](../advisor.md) · [批次复核](../batch-review.md)

**150 项均为内部计划目标，正式独立签收与公开发布均待核验。** 本表按注册表顺序列出各项目标、输入和复验要求。目标版本只用于排期，不改变当前软件版本。每组的撤回和外部待验要求适用于该组全部十项。每 50 项实际签收后需复查历史回归、修复并复测。另行核准许可、公开素材、历史和自有目标后，核对 GitHub、ModelScope、AtomGit 三份公开代码及回读凭据。

| 工序 | 编号 | 计划版本 | 操作说明 |
| --- | --- | --- | --- |"""

USAGE = """## 逐项复验

1. 在仓库根目录运行下方命令。把 `n` 改成目标编号。样例只用于本机复算，实际输入需预先确认许可并脱敏。所有顶层字段必填，数值是否限整数以具体工具为准。嵌套结构按 `sample` 输出填写。
2. 核对 `result.json` 的数据、警告和表列附件，按反例改一处输入，在**新目录**复跑并检查拦截或提示。附件列只列出本地内置样例的额外文件。CLI 包还保留 `input.json`、`result.json`、`manifest.json`，含完整输入，不可直接公开。
3. 单项 HTTP 测试检查执行、附件回读、重复请求和缺项。另运行各组列出的业务测试核对算法，点击组内用例文件可查其余边界。文件一致性检查和本机回归均不能代签。

```sh
n=133
workdir="$(mktemp -d)"
.venv/bin/python -B -m frametrace.production_lab sample "$n" > "$workdir/request.json"
.venv/bin/python -B -m frametrace.production_lab run "$n" --input "$workdir/request.json" --out "$workdir/output"
.venv/bin/python -B -m pytest -o addopts= -q "tests/production_lab/test_gateway.py::test_real_http_roundtrip[$n]"
```

同题评审维持 Codex Image、Seedream、MiniMax 三家同一输入与单家预算上限。先核原件、许可、锁区及技术门槛，再匿名评图。缺图、平局或席位分歧时保留原稿。此计划不发起付费任务、开通服务或启动 UE。"""

FOOTER = """## 维护方式

本表由 [计划生成器](../../tools/production_lab_plan.py) 读取本地注册表并逐项复算内置样例生成。修改功能描述、字段、判据或示例输出后重新生成，避免手编。检查模式只比较本表内容，不能证明实现未变或已通过外部复验。

```sh
.venv/bin/python -B tools/production_lab_plan.py
.venv/bin/python -B tools/production_lab_plan.py --check
```"""


def cell(value: str) -> str:
    return (
        escape(" ".join(value.splitlines()), quote=False)
        .replace("|", "&#124;")
        .replace("`", "&#96;")
    )


def entry(f: Feature) -> str:
    report, _ = execute(f, f.example)
    files = "<br>".join(
        f"`{n}`" for n in sorted(row["name"] for row in report["files"])
    )
    fields = "<br>".join(
        f"`{cell(key)}` {cell(label)}（{KINDS[type(example)]}）"
        for key, (label, example) in f.fields.items()
    )
    return (
        f"| {f.step} · `{f.target}`<br>**{cell(f.title)}**<br>{cell(f.goal)} "
        f"| {fields} | {files or '仅结构化结果'} "
        f"| {cell(f.acceptance)}<br>**反例**　{cell(f.negative)} |"
    )


def render() -> str:
    items = registry()
    if set(REVIEWS) != set(GROUPS) or len(GROUPS) * 10 != len(items):
        raise ValueError("请同步更新工序复核说明")
    index, sections = [INTRO], [USAGE]
    for group_index, name in enumerate(GROUPS):
        start = 101 + group_index * 10
        end = start + 9
        family = FAMILIES[group_index // 5]
        first = items[start].describe()
        if first["group"] != name:
            raise ValueError(f"工序与编号不符 {start}")
        anchor = f"group-{start}"
        index.append(
            f"| [{name}](#{anchor}) | {start}–{end} | {first['target']}–{items[end].target} "
            f"| [{first['family']}](../lab-{family}.md) |"
        )
        review = REVIEWS[name]
        test = f"tests/production_lab/test_{family}.py"
        sections.append(
            f'<a id="{anchor}"></a>\n\n'
            f"## {start}–{end}　{name}\n\n"
            f"- **撤回**　{review.undo}\n"
            f"- **外部待验**　{review.pending}\n"
            f"- **[业务回归](../../{test})**　`.venv/bin/python -B -m pytest -o addopts= -q {test}::{review.test}`\n\n"
            "| 目标版本与任务 | 输入字段 | 样例附件 | 验收依据与反例 |\n"
            "| --- | --- | --- | --- |\n"
            + "\n".join(entry(items[n]) for n in range(start, end + 1))
        )
    return "\n\n".join(["\n".join(index), *sections, FOOTER]) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成制作实验室逐版计划")
    parser.add_argument("--check", action="store_true", help="只检查差异，不写计划")
    args = parser.parse_args(argv)
    expected = render().encode("utf-8")
    if PLAN.is_symlink() or PLAN.parent.is_symlink():
        raise ValueError("计划文件及所属目录不能是符号链接")
    if PLAN.is_file() and PLAN.read_bytes() == expected:
        print("计划与注册表一致，150 项、15 组")
        return 0
    if args.check:
        print(
            "逐版计划缺失或有差异，请运行 tools/production_lab_plan.py 重新生成",
            file=sys.stderr,
        )
        return 1
    PLAN.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=PLAN.parent) as scratch:
        path = Path(scratch) / PLAN.name
        path.write_bytes(expected)
        path.replace(PLAN)
    print("已更新 docs/production-lab/版本计划.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
