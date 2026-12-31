# 制作实验室 · 本机操作手册

本页对应「基础」。[进阶 251–400](../production-plus/README.md) 包含五套讲解流程、动效输出和独立的离线观察入口。两批记录按各自的计划与目录核对。

[150 项逐版计划](版本计划.md) · [工业资产](../lab-industry.md) · [技术视频](../lab-post.md) · [业务交付](../lab-delivery.md) · [预览版本说明](../../CHANGELOG.md)

在项目中打开 **制作中心 → 制作实验室**。先保存工作台改动，等在建的工程完成，退出审阅状态。实验室按 15 个工序分组，101–250 为新目标编号，12.0.0–14.49.0 为计划版本。当前应用版本仍由 `frametrace/version.py` 定义。实验室不向云端提交订单，不改动主时间线，不自动签收或发布。

## 离线验收台

拿到离线包后先解压，用浏览器打开 `镜证离线验收.html`。单独保存该页即可离线使用。无需安装镜证、登录账号或启动本地服务。初始项为 134，左栏按编号、岗位或工序筛选。手机上点「选择项目」。

1. 打开「查看输入与输出」或下载「完整样例 ZIP」。页面展示生成时的教学结果。复跑、改参数或试做回退时，请在对应工具上操作。每项的正常结果、反例、回退和现场要求各有一个复选框，只勾选实际完成的步骤。
2. 按需点「开始计时」。切换项目时暂停。没有原件时填写缺少的材料，选择「待补材料」。出现偏差时填入预期、实测及复现步骤，选「发现问题」。
3. 选择「现场符合」前需核完四项，填写代号、环境、观察与原件索引，在本地计算附件指纹。原件超过 64 MiB 时可选受控索引文件，并另行保管原件。正文中仅写脱敏信息。文件名和所选原件不进入导出记录。
4. 暂存依赖当前浏览器及文件位置。请勿多窗口同时填写，关页或移动文件前点「导出记录」并确认 JSON 已下载。再次打开同版本页面可导入。相同编号内容冲突时整份拒绝导入，保留原记录。不同人员的记录分别保管。

维护者可在仓库根目录生成新页面。打包时运行全部 150 个教学输入，逐个复核文件清单。输出必须是新文件。可选 `--lesson` 指向已核验的教学片目录，`--probes` 指向包含同版 `observations.json` 的脱敏复验目录。默认不嵌入上述两类私有资料。

```sh
work=$(mktemp -d)
.venv/bin/python -B tools/lab_intake.py pack --out "$work/镜证离线验收.html"
```

收到观察记录后，用 `.venv/bin/python -B tools/lab_intake.py inspect /path/to/记录.json` 核对格式、计划、工具摘要和计数。该命令不核实身份、原件内容或实际耗时。记录始终标记 `independent_acceptance=false`，不导入正式签收台账。签发规则见[本地复验说明](../batch-review.md)。

## 先用一个样例确认环境

已有 Python 3.12 和前端锁定依赖时，在仓库根目录执行以下命令。首次安装见[安装说明](../pipeline-registry.md)。`FT_HOME` 指向全新的私有目录，避免将测试内容写入现有工程。

```sh
(cd client && npm run build)
work=$(mktemp -d)
FT_HOME="$work/demo" FT_DEMO_BUILDS=manual .venv/bin/python -B -m uvicorn frametrace.app:app --host 127.0.0.1 --port 18836
```

1. 打开 http://127.0.0.1:18836 ，在实验室查找 `111`，按回车。检查孔径、偏心、外径和单位。点「运行并保存」。右侧先看是否标注「样例输入」。
2. 在 `part.glb` 旁点「预览」。拖动、方向键、加减键可调整视角，Home 复位。浏览器无 WebGL 时可看网格尺寸和面数。GLB 用米，界面包围盒用毫米；加工尺寸需核对图纸、公差与 STEP 实体，不能用显示网格代替。
3. 修改孔径后重算，打开「运行记录」对照前后参数。复用历史输入会替换当前工具草稿并保留来源。已有结果只读。跨修订或目录变更只允许回看和核对，防止把旧版依据直接带入新版。
4. 换到 `101`，用表格或 JSON 编辑明细。可在同一次打开期间切换工具，收藏保存在浏览器。未运行的草稿在关闭时有确认提示。先「保存输入」可保留表单 JSON，下次在相同工具「载入输入」。核稿报告和单件附件另行下载。

## 从业务问题开始

| 目标 | 建议顺序 | 核验重点 |
| --- | --- | --- |
| 零件或装配交接 | 101 查缺页，102 统一公差，111–120 参数化出图，121–130 检查几何与运动 | 读回实体，检查轴线、单位和基准。连续相交仅覆盖固定朝向的匀速平移盒体 |
| 萤石分选讲解 | 134 固液和组分闭合，133 反算，140 干基流向，173、176、171 图表，210 讲稿，181 / 185 字幕 | 同一时间、同一边界、同一干基。复核品位与回收率的不同分母 |
| 电力指标复核 | 141 表底，142 分时价格，143 倍率，150 引文字幕，210 讲稿 | 先核量纲、时间与口径，再核字幕。演练价格不能代替真实合同 |
| 专业后期 | 151 / 160 剪辑交换，161–170 运镜，171–180 图形，181–200 字幕和音频 | 核对帧率、时间码、音频格式和各自软件的导入效果。未自动启动 UE |
| 业务规则与模型评测 | 201–220 引文、时点和权限，221–230 三家同题核对，231–250 编排与交付 | 同一输入、参考图、保护区域和各家预算上限。缺一家、授权不明或盲评有争议均不可自动采用 |

各工具只读取明确提交的参数。通常由制作者核对后将上一环节的数据带入下一步。下方萤石例子给出了一条真实可执行的跨工具数据链，模型、运镜、旁白和技术知识可分开复核。场景候选沿用 Codex Image、Seedream、MiniMax，未固定胜者。报价、订单与票据由用户带入核查，不能据此宣称真实扣款或真人盲测。

## 从物料表生成一段 24 秒的讲解

[示例程序](../../examples/lab-fluorite/split.py)固定使用教学数据。每小时 100 吨矿浆，40 吨固体，60 吨水。给矿干基品位 42%，精矿品位 90%，尾矿品位 10%。两条算法分别从浆体数据和品位反算精矿、尾矿与回收量，出现超差会停止。脚本和图表共用结果。SRT 阅读速度与间隔通过后生成四镜可交互页面，目录里保留每步输入和清单。

```sh
work=$(mktemp -d)
.venv/bin/python -B examples/lab-fluorite/split.py "$work/lesson"
```

打开 `lesson/index.html` 可播放和拖动进度。另有[导出命令](../../examples/lab-fluorite/render.mjs)，从全新目录独立执行上述工作流，输出无声 H.264、字幕和 `probe.json`。需要本机可导入的 Playwright、Chromium、FFmpeg 与 ffprobe。Node 找不到 Playwright 时，可用 `LAB_PLAYWRIGHT` 指向已安装的 `playwright/index.mjs`，`LAB_BROWSER` 指向匹配的浏览器可执行文件，`LAB_PYTHON` 指向开发环境的 Python。命令不会安装依赖。

```sh
node examples/lab-fluorite/render.mjs "$work/movie"
```

## 命令行、接口与存储边界

```sh
work=$(mktemp -d)
.venv/bin/python -B -m frametrace.production_lab list
.venv/bin/python -B -m frametrace.production_lab sample 111 > "$work/inputs.json"
.venv/bin/python -B -m frametrace.production_lab run 111 --input "$work/inputs.json" --out "$work/case" > "$work/receipt.json"
pin=$(.venv/bin/python -c 'import json,sys; print(json.load(open(sys.argv[1]))["manifest_sha256"])' "$work/receipt.json")
.venv/bin/python -B -m frametrace.production_lab verify "$work/case" --pin "$pin"
```

- 独立命令行只操作指定的本地文件。输入与报告按 UTF-8 JSON 保存，输出目录必须全新。清单摘要请另存。文件回读核对缺失、新增、替换、符号链接及输入与结果关系。`catalog_matches=false` 意味着执行目录已变化，需要另行复核。验证未接入工作区权利台账，不能代替授权复查。
- 工作台读取 `GET /api/lab/catalog`，请求体带 `catalog`、`step`、`inputs`、唯一 `client_id` 和可空的 `parent`。以同源 `X-FrameTrace: local` 提交 `POST /api/lab/{pid}/{v}/run`。返回结果、附件清单、任务编号与输入来源。相同请求编号的相同任务可安全重试，变更输入要换编号。
- 同一路径前缀下，`GET history?step=111&before=0` 每页至多 20 条，按 `next` 继续。`GET runs/{job}` 回看，`GET runs/{job}/file/{name}` 读取。变更后端目录、跨修订写入、归档、撤权或附件异常时停止原操作。输入错误修正后再试，429 表示本机计算位已满。
- `lab_runs` 和 `lab_files` 保存在工程 SQLite 工作区。运行前后检查修订，回读时追查同一修订、同一工具的父记录与原始媒体许可。单次输入 2 MiB、结构化输出 4 MiB、附件总量 24 MiB、单工程记录 512 MiB，派生链最多 128 层。两路并发计算，满额后先备份，再另建工程。工作区备份会核对记录、附件及父链关系。
- **只输入已经授权且已脱敏的内容。** 工作区、历史、导出的输入和命令行目录保留原文。第 214 项仅对 `reduced.json` 降低可识别性。备份、清单和完整工程均不应直接公开。已下载文件不受本地后续撤权控制。

## 复现与验证

```sh
.venv/bin/python -B tools/production_lab_plan.py --check
.venv/bin/python -B -m pytest -q tests/production_lab
(cd client && node --experimental-strip-types --test *.test.mjs)
work=$(mktemp -d)
.venv/bin/python -B tools/production_lab_replay.py --out "$work/book"
node tools/check_lab_ui.mjs chromium "$work/chromium"
node tools/check_lab_ui.mjs webkit "$work/webkit"
```

`book/index.html` 可离线搜索，包含逐项输入、结果、附件与验收依据。浏览器脚本必须先构建前端，依赖方式同导出命令。不同浏览器应分别使用匹配的可执行文件。每次启动全新本地服务，限制回环访问，执行所有样例、每种附件格式、表单编辑、非法输入、历史复用和重新加载。检查结束后回收临时工作区。

逐字节结果比较时要保留 STEP 头中的导出时间。时间即使是唯一差异也会改变摘要，不能以网格相近为由跳过原文件校验。浏览器重写 JSON 时会把 `1.0` 序列化为 `1`。离线验收台的单文件下载和完整样例 ZIP 都保留打包时的原始字节。要复核第 142 项，请用下载文件，避免复制页面预览。样例清单摘要在「查看输入与输出」末尾，另存后即可用上文 `verify` 命令核对解压目录。

用[本地复验说明](../batch-review.md)核对示例与实际工程的差异。
