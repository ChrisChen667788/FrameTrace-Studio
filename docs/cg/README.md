# CG 工程复验

从[安装说明](../../README.md#本机启动)启动服务后，打开[逐帧审片](http://127.0.0.1:8826/cg/)读取自有素材，或在[工程复验](http://127.0.0.1:8826/cg/engineering.html?stage=1)筛选检查项。网页选中一个条目后显示复测命令与还需要的证据。本地网页只列出检查方法，带复测结果的离线页由运行器另行生成。

## 从公开算例开始

使用[可复算样例](../../examples/rc4/README.md)获取 STEP、碰撞结果、湿磨事件与法兰对照页。没有本机三维工程时可以[直接操作对照页](https://chrischen667788.github.io/FrameTrace-Studio/rc4/inspect.html)。画面中的变暗占比针对一个测试样本。真实装配的生产母版、镜头表、试渲参考及其摘要由项目方提供。

## 工具和基线

| 入口 | 能力与操作 | 复验范围 |
|---|---|---|
| `tools.cg_coupling_stage` | run 与 verify 实验，按需另传仪表 CSV | [相间交换](coupling-stage.md) · [转动与湿磨](dynamics-next.md) |
| `tools.cg_precision_stage` | inspect 检查实体，gauge 试配，replay 比对来源，assembly 复核装配 | [几何试配](precision-stage.md) · [零件与装配](assembly-next.md) |
| `tools.cg_playback_stage` | 绑定源片、代理、剪辑命令和音轨，检查变更区间 | [代理回读](playback-stage.md) · [剪辑](edit-next.md) |
| `tools.cg_finishing_stage`、`tools.cg_stage_room` | inspect 生成切点报告，verify 校验报告及帧图，最后生成单文件 HTML | [画面检查](finishing-stage.md) · [交接](delivery-next.md) |

各入口可先运行 `python -B -m 模块名 --help`。工作站需具有 Python 3.12、FFmpeg 和 ffprobe。与核心依赖分开的色彩处理包见 [requirements-color.txt](requirements-color.txt)，相机标定还需 OpenCV 及适用的色彩配置。参见[可选工作区](../production-workshop/external-storage.md)。

以下示例运行两组各 200 项的具名基线和对应额外反例。将输出改成未占用的绝对路径，启用工作卷时应位于其 projects 目录下。输入不全、跳过、缺项、用例失败或执行期间源码变更会阻止生成结果页。每批结果含日志、XML 和来源摘要。

```sh
uv sync --locked --python 3.12
uv run --with numpy python -B -m tools.cg_engineering "$PWD/engineering-review"
uv run --with numpy python -B -m tools.cg_engineering --stage "$PWD/stage-review"
```

上表和接口中的编号指工程目标，当前源码预览标签为 `v8.6.0-rc.4`。本机报告不自动签收。工程尺寸和碰撞数据需按设备实测值校准。公开示例取代不了现场工艺验收。
