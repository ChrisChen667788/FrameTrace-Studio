# 镜证制作实验室 · 工坊 401–550

[逐项计划、正反例与回退](版本计划.md) · [现场工程](../workshop-plant.md) · [剪辑与运镜](../workshop-studio.md) · [企业运营](../workshop-ops.md) · [预览版本说明](../../CHANGELOG.md)

## 先试一次改稿

在镜证中打开项目，保存正在编辑的内容，进入 **制作中心 → 制作实验室 → 工坊**。全部目录可查 101–550。基础、进阶、工坊各有 150 项，编号用于定位工作步骤。正式发行版本由应用清单管理。

| 内部排期 | 可操作的工作 | 如何判断本次改动有效 |
|---|---|---|
| 18.0.0–18.49.0 | 401–450 设备实体、出图、选矿、热力和检修 | 打开 401，保持法兰厚度 12 mm、安装孔径 10 mm，孔数从 6 改为 9。STEP 应少去 900π mm³，标称外廓仍为 120 × 120 × 80 mm |
| 19.0.0–19.49.0 | 451–500 交换、运镜、工业动效、字幕、声音与图像 | 打开 461，用两种投影检查轨迹，拖动逐帧定位，下载可修改的控制点和 glTF。核对首帧、过渡帧与末帧 |
| 20.0.0–20.49.0 | 501–550 知识评测、服务产能、匿名复核、资源与交接 | 打开 511，保留 1,800 件、每件 120 秒和启动 600 秒。把通道从 3 改为 1，24 小时完成量从 1,800 变为 715，积压 1,085 件 |

参数修改后点击「运行并保存」。在运行记录中回看旧结果并复用输入。每次用不同文件名下载，旧包原样保留。源文件权限被收回时停止复用。在历史项目上执行修改前应核对当前修订。

## 把同一组数据做成讲解材料

从「讲解流程」直接进入以下八个场景。运行后用「图表预览」检查标注，再下载讲解素材包。图、讲稿、字幕和指标取自同一条已保存记录。未运行的新输入不能覆盖旧稿。导出前会重算并比对内容。

| 编号 | 讲解用途 | 需人工确认 |
|---|---|---|
| 401 / 411 | 法兰接管名义尺寸、两端孔径极差 | 尺寸单位、图号和测量方向。极差不能认定为圆度 |
| 421 | 尾矿回水与补水 | 湿基含固量、现场水密度及需水上限。样例回水 60、补水 40 m³/h。需水量改为 45 后，回水 45、补水 0，富余 15 m³/h 单列 |
| 431 | 抽汽机组 | 样例轴功率 7,500 kW，供热 4,000 kW。发电机端实发电量另需计量记录 |
| 441 | 故障与修复 | 核对观察期、停运和恢复区间，异常样本应留存原件 |
| 501 | 原文逐字核对 | 字符区间吻合仍需人工确认语义和上下文 |
| 511 | 服务通道产能 | 三个时间窗从同一时刻起算，工作不跨通道拼接，假定无新到件 |
| 531 | 制作空间 | 核对机位、拍摄时间、原码率和代理码率，另留备份余量 |

解压讲解包可见 `brief.svg`、`brief.txt`、`brief.srt`、`brief.json`、`case.zip` 和 `index.json`。字幕按每个数据点 3 秒排布，配音后应按实际音轨复核。指标保留原始值，画面最多显示三位小数。不同图表用各自的最大值缩放，跨图比较看数值与单位。无音轨，无云端推理。

## 离线复演和改动定位

在已安装依赖的仓库根目录执行，文件写入新建临时目录。`verify` 默认核对清单、输入、结果和附件，`--rerun` 还在当前工具目录复算。清单指纹须另行保管，随包指纹仅便于检查传输错误。

```sh
D="$(mktemp -d)"
PY=.venv/bin/python
"$PY" -B -m frametrace.production_workshop sample 421 > "$D/a.json"
"$PY" -B -m frametrace.production_workshop lesson 421 --input "$D/a.json" --out "$D/a.zip" > "$D/a-log.json"
"$PY" -c 'import json,sys;print(json.dumps(json.load(open(sys.argv[1]))|{"demand":45}))' "$D/a.json" > "$D/b.json"
"$PY" -B -m frametrace.production_workshop lesson 421 --input "$D/b.json" --out "$D/b.zip" > "$D/b-log.json"
A=$("$PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))["pin"])' "$D/a-log.json")
B=$("$PY" -c 'import json,sys;print(json.load(open(sys.argv[1]))["pin"])' "$D/b-log.json")
"$PY" -B -m frametrace.production_workshop verify "$D/b.zip" --pin "$B" --rerun
"$PY" -B -m frametrace.production_workshop compare "$D/a.zip" "$D/b.zip" --pin "$A" --after-pin "$B"
```

`list` 列出工坊目录。所有任务可用 `run 编号 --input 文件 --out 新文件.zip`。单包保留 `manifest.json` 的 SHA-256，讲解包保留 `index.json` 的 SHA-256。比较仅接受同一工具同一目录标识，列出变化的输入字段、结果字段和附件名。旧目录记录可以保留核对，不能冒用新目录复算。

## 导出可播放样片

需要本地 Playwright Chromium、Node、FFmpeg（含 libx264）、ffprobe 和中文字体。非默认安装时设置 `LAB_PLAYWRIGHT` 为模块入口、`LAB_BROWSER` 为 Chromium 可执行程序、`LAB_PYTHON` 为本机项目解释器。用可创建硬链接的输出目录。

```sh
D="$(mktemp -d)"
node tools/export_lab_motion.mjs "$D/process.mp4" 471 472 473 474 475 476 477 478 479 480 > "$D/process.json"
node tools/export_lab_motion.mjs "$D/metrics.mp4" 421 431 511 > "$D/metrics.json"
```

每段可写成 `421=改后参数.json`。最多 24 段，1280 × 720、24 fps，首尾都采样。工坊轨道按帧取值。源文件保留动画，不在渲染环节加载外部 SVG 或执行上传代码。导出后应检查字幕同步、帧数、位置和字体，异机渲染需另做比对。

## 在 Blender 重建接管对照和相机轨迹

从仓库根目录运行。要安装工坊的 CAD 依赖和 Blender，本机验证版本为 Blender 5.3.0。在没有默认命令的机器上，可向重建命令追加 `--blender 可执行文件路径`。仅使用 401 与 461 的固定样例。命令在临时目录生成素材，另起 Blender 进程复开工程并核对，输出目录已存在时退出。

```sh
D="$(mktemp -d)"
.venv/bin/python -B -m tools.build_workshop_blend "$D/scene"
blender -b --factory-startup --disable-autoexec "$D/scene/FT401-461.blend" \
  --python-exit-code 2 -P tools/check_workshop_blend.py -- "$D/scene/camera-input.json"
```

打开 `FT401-461.blend` 后，`Comparison` 为对照机位，`Hole layout` 为孔位俯视，切到 `FT461_Travel` 可从第 0 帧播放到第 96 帧。工程附带 6H、9H 两版源文件和相机轨迹。请另存后再改。工具不会自动渲染、发单或上传。

- **两套坐标**　接管 GLB 来自工程 Z 轴朝上的模型，在默认 glTF 导入后绕 X 轴旋转 −90°。相机按 glTF 的 Y 轴朝上导入，先核对每个采样点的 (x, −z, y)，再按展示比例 0.04 缩放并平移 (−0.18, −0.18, 0.146) 米。相机改用 32 mm 镜头跟踪高 25 mm 的目标。原始轨迹和工程尺寸保留。
- **复开检查**　`scene-check.json` 记录三角面数、采样数、位置误差与最小画幅余量。检查器用射线抽测两件接管的安装孔、盘面和管口，检查对照图与俯视图的边界，再逐帧投影两个包围盒。运镜时每边至少留 8%。这一阈值只用于本示例。
- **适用范围**　报告仅针对该场景和指定轨迹。网格与投影检查无法验证公差、外观等级、动态遮挡或加工质量。制造验收仍须核对原图、实物与独立测量记录。

## 项目接口和权限

`GET /api/workshop/catalog` 提供 `revision`、字段定义和讲解模板。路径前缀为 `/api/workshop/{pid}/{v}`，前端复用现有本机项目的权限、历史和附件存储。

| 请求 | 输入与返回 |
|---|---|
| `POST /run` | `catalog`、`client_id`、`step`、`inputs`、`parent`。首条父记录为 null。同一请求号同内容重试复用原结果，换输入应换号 |
| `GET /history?step=421&before=0` | 按版本分页读历史。记录详情与单个文件沿用 `/api/lab/{pid}/{v}/runs/{job}` 及原附件路由 |
| `GET /cases/{job}?result_sha256=…` | 预览摘要匹配时导出完整单包 |
| `POST /lesson` | `catalog`、`recipe`、`job`、`result_sha256`。返回素材和原始复演包。下载前后均检查授权 |

单项输入 2 MiB、附件总量 24 MiB。多个目录共用每项目 512 MiB 记录额度与两个本机工作槽。材料只交给获授权的接手人。匿名评审不能向打分者展示主持人原件包。Codex Image、Seedream、MiniMax 保留同题、同预算、许可与匿名规则。缺件、争议、平局均不替换原稿。

## 现场观察与正式验收

打开离线 HTML 可逐条回看样例、下载原始包、计时、填写观察和导出 JSON。建议先按编号或岗位筛选。缺原件选「待补材料」。页面没有接入现场原件库，无法代表客户签收。运行 `.venv/bin/python -B tools/workshop_review.py inspect 观察文件.json` 核对批次、字段和覆盖范围。构建离线页用 `plan --check` 和 `pack --out 新文件.html`。

任意复杂图纸重建、制造精度认证、异机打开、真实剪辑器互换、付费账单、真人盲评和客户验收，需要对应的原件、设备或人员。每满 50 个正式签收目标才进入[批次复核及同步](../batch-review.md)。

## 可选的大模型导演试验

这个命令行入口只处理 401、411、421、431、441 和 511 六个内置教学场景。默认只写提示词与工坊结果摘要。现有工作台、离线案例和 `export_lab_motion.mjs` 仍保持本地计算。请用新目录保存每次结果。

```sh
D="$(mktemp -d)"
.venv/bin/python -B -m tools.direct_workshop "$D/preview"
```

在线运行需安装开发依赖里的 httpx。明确添加 `--live` 才会用现有 WorkBuddy 本机配置，通过 OpenAI Responses 接口请求一份六章导演稿，可能消耗推理额度。`--profile` 选取配置记录的模型 ID 作为授权来源，实际请求模型固定为 `gpt-6.3-astra`。同名配置有歧义时停止，不写入密钥。可显式给出两条不同的线路，仅当第一条返回 429 且明确为 `insufficient_quota` 时顺序切换。限流、超时、错误模型和不完整输出都不会触发下一次生成。此入口未实现跨厂商自动转单。

```sh
.venv/bin/python -B -m tools.direct_workshop "$D/live" --live --profile gpt-6.3-astra
```

在线成功后保留 `directions.json`、`validated.json`、`review.json` 和运行摘要。模型为每章选标题、条图或柱图、配色和字幕措辞。本机用占位符回填每条指标的名称、值与单位。缺项、重复、额外字段、未授权格式或时窗倒序会被拒绝。结构检查无法判断所有工程语义，尤其要核对功与功率、相近读音和累积口径。请先复核再渲染。

已有稿件可直接从下列命令开始。将另存的导演稿路径传给 `--replay`。复演按当前演练数据重算。先比对前后 `run.json` 的来源和提示词摘要。渲染需 Playwright、Chromium、FFmpeg 和中文字体，非默认安装位置沿用前述 `LAB_PLAYWRIGHT` 和 `LAB_BROWSER`。

```sh
.venv/bin/python -B -m tools.direct_workshop "$D/reviewed" --replay "$D/live/directions.json"
node tools/render_directed_workshop.mjs "$D/reviewed/validated.json" "$D/film.mp4"
```

影片每条 5 秒，另写同名 SRT。可选的配音合成命令读取双声道 48 kHz PCM16 WAV 和已核对的逐句起止毫秒数组，例如开头两项为 `[[0,4800],[5730,9060]]`。原录音切段不能重叠，完整文件应与全片句数一致。过长的句子需要重录。合成时保留原画面码流，重新建立音频时间戳。完成后复听每句的首尾、单位和数字。

```sh
.venv/bin/python -B -m tools.align_workshop_voice "$D/film.mp4" voice.wav spans.json "$D/narrated.mp4"
```

## 可选的逐镜编排与本地合成

旧版六场景试片的导演稿每条指标占五秒。新入口接受逐镜计划，供本地修订旧片、按录音排课和按动作编排。它选择已备好的素材，保留依据、时长和画面选择理由。不会自动补拍、调用云模型、解析图纸或改变默认工作台。工坊算例、语音工具和各类制片脚本仍可独立运行。

### 选择什么画面

| 镜头的讲解目的 | 候选类型，优先级由左到右 | 人工核对内容 |
|---|---|---|
| `site` 现场事实 | `field` | 时间、地点、设备状态能否由实拍证明 |
| `geometry` 标称外廓 | `cad` | 源尺寸、单位、轴向、导入朝向和标注 |
| `process` 物料回路 | `process_animation`、`engineering_diagram` | 流向、节点、进出量和设计口径 |
| `mechanism` 设备机理 | `section`、`engineering_diagram` | 追踪对象、运动顺序与介质隔离 |
| `metric` 统计量 | `measurement_plot`、`data_motion` | 原始读数、单位、样本范围和分母 |
| `lesson` 原理教学 | `worked_example`、`data_motion` | 案例状态、论据与推断的界限 |
| `story` 业务故事 | `pen_strokes`、`storyboard` | 人物连续、行动与旁白的落点 |

### 创建本地计划

例如把一段已审查的 10 秒工艺片规范为 24 fps、1280×720 H.264 MP4。片头时间为零，`source` 表示有一路 48 kHz AAC，`silent` 表示文件不含音频。静音镜头在合成时补等长静音。用 `shasum -a 256` 读取素材摘要，填入下列计划的 `sha256`。示例保留无效摘要，防止未核对即直接使用。

```json
{
  "schema":"frametrace.route.v1", "fps":24,
  "shots":[{
    "id":"S01", "intent":"process", "audio":"source",
    "claim":"回水和补水进入同一用水点",
    "evidence":"演练记录 421 第 1 行", "scope":"工艺示意",
    "timing":{"mode":"locked","in":0,"out":240},
    "cues":[{"frame":0,"label":"回水"},{"frame":120,"label":"补水"}],
    "candidates":[{
      "kind":"process_animation", "media":"clips/flow.mp4",
      "sha256":"替换为文件的 64 位十六进制摘要", "frames":240, "audio":"source",
      "evidence":"演练记录 421 第 1 行", "reviewed":true,
      "rights":{"status":"granted","use":"local_review","reference":"内部试作许可记录"}
    }]
  }]
}
```

将 `plan.json` 和 `clips` 放在同一工作目录，在仓库根目录执行。输出文件须不存在。

```sh
D=/path/to/review
.venv/bin/python -B -m tools.route_workshop "$D/plan.json" "$D/cuts.json"
.venv/bin/python -B -m tools.assemble_routed_film "$D/cuts.json" "$D/review.mp4"
```

- `locked` 用全片起帧和排他结束帧，后一镜起点必须与前一镜终点一致。锁定的是时间窗。合片会重编码 AAC，需逐字节保留原声时，另行校验时长后整轨复制并比较音频摘要。
- `{"mode":"voice","ms":5630}` 按已经确认的录音及停顿时长向上取整为 136 帧。`{"mode":"event","frames":240}` 以动作时长为准。事件与手绘必须给出本镜内单调递增的提示帧。提示用于校核与交接，不会驱动外部动画生成。
- 只有已审、用途明确为本地复核、依据相同、音轨和帧数匹配的素材进入排序。同级并列时停止，请看片后保留唯一选中结果。所有用途、内容与许可字段由提供者据实填写。程序无法判断原件真实性、实际授权、录音中是否缺字或动态字幕是否遮挡。生成素材不得标作现场记录。新增生图沿用已有同题盲选流程，本入口不按厂商选图。
- 合成器按清单验文件、逐帧时基与音频连续性，源音轨与画面相差一帧及以上即拒绝。只接收清单目录内部普通文件。独立调用合成器时，输入清单须先经复核，合成器只做技术校验。镜头上限 128，合计 30 分钟、4 GiB。长课按章处理。使用本机 POSIX 文件系统、FFmpeg 和 ffprobe，输出 48 kHz 立体声。
- 建议输入规范化为同一 SDR 色彩空间。无矩阵标记的 YUV 采用与 swscale 默认值对应的 SMPTE 170M 假设。混合格式重编码时输出 BT.709 矩阵。明确标注的 PQ、HLG 或 BT.2020 色域应先做色彩转换。此处不做 HDR 母版、制造认证或自动签收。

## 工业品三维导演演练

制作实验室 401 法兰接管、404 换热器错排管板的「三维导演」提供预览、离线基准、导入导演稿与模型配置。浏览器只生成命令及不含密钥的配置文件。在本地终端审阅执行。只使用内置的标称算例，不读取当前项目、客户图纸、用户在工坊修改的尺寸或历史素材。不自动切换通用模型，不启动 UE。

### 先试本地工程

从仓库根目录执行。沿用工坊的 Python 环境，需安装 OCCT 工坊依赖、Pillow 和 httpx。真实渲染需 PATH 中可用 Blender，实测 Blender 5.3。视频还需 FFmpeg 与 ffprobe。每一步都使用尚不存在的输出目录。

```sh
P=.venv/bin/python
"$P" -B -m tools.direct_scene topic --step 401
"$P" -B -m tools.direct_scene control --step 401 --baseline
"$P" -B -m tools.direct_scene inspection --step 401 --inspection
"$P" -B -m tools.render_scene control control-out --motion
"$P" -B -m tools.render_scene inspection inspection-out
```

默认 CPU。Apple Silicon 可加 `--device METAL`，另支持 CUDA、OPTIX、HIP，无法启用指定设备会报错。`--width 640 --samples 2` 可做小样。正式对比保持设备、分辨率、采样数和 Blender 版本一致。默认保存带关键帧的 `scene.blend`、STEP、GLB、首中尾 3 张 1920×1080 PNG、遮罩和测量。`--motion` 另渲染 72 帧、24 fps、1280×720 静音视频，支持 `--film-width` 和 `--film-samples`。

### 自选模型

- 客户端专属模型可在已授权客户端内处理 `topic/prompt.txt`，把纯 JSON 放在项目外，再用 `--replay` 导入。本地回放记录无法证明服务商身份、额度或费用。切勿把代理的客户端专用凭据填入独立接口。
- 独立端点配置仅有下述四个字段。协议可选 `responses`、`chat_completions` 或 `messages`，对应完整请求 URL，HTTPS 或本机环回 HTTP。模型 ID 必须与服务端响应一致。只使用自己核实的端点和配置，密钥从相应环境变量读取，不要写进配置、提示词或仓库。
- 仅 `--live` 发送请求。调用前核实额度、价格及授权。默认上限为 2600 输出 token，支持 `--max-tokens 512–4096`。可用 `--profile gpt-6.3-astra` 选取本机已授权的官方直连接口。不会自动读取后备账号。仅显式追加 `--fallback gpt-6.2-sol` 并收到额度不足响应时，才使用第二个配置的凭据请求同一 Astra 模型。普通限流、拒绝访问、协议或模型不符均不换路重试。

```json
{"protocol":"chat_completions","model":"your-exact-model-id","endpoint":"https://host.example/v1/chat/completions","api_key_env":"SCENE_API_KEY"}
```

```sh
# 任选一种首稿来源，默认示范本地回放
"$P" -B -m tools.direct_scene draft --step 401 --replay "$HOME/Downloads/scene-401.json"
# "$P" -B -m tools.direct_scene draft --step 401 --live --config "$HOME/Downloads/scene-provider.json"
# "$P" -B -m tools.direct_scene draft --step 401 --live --profile gpt-6.3-astra
"$P" -B -m tools.render_scene draft draft-out --motion
"$P" -B -m tools.direct_scene feedback --step 401 --refine draft-out
# 让所选客户端处理 feedback/prompt.txt。也可将下面的 --replay 及其路径换成 --live 和配置选项
"$P" -B -m tools.direct_scene revised --step 401 --refine draft-out --replay "$HOME/Downloads/scene-401-review.json"
"$P" -B -m tools.render_scene revised revised-out --motion
```

导演稿控制影棚、金属外观、三盏矩形灯及三段关键机位参数。几何由本机确定，拒绝代码、外部素材路径、模型自行增加的结构字段及异常数值。`run.json` 标明模式、题目与导演稿摘要、可用的模型回执。复审只反馈上轮受限参数和数值诊断，不发送模型意图原文、图像、文件或路径。首题仰角最高 70°，复审允许 85°，后者还增强了孔位目标。独立回放允许 85° 以兼容已复审的导演稿。

### 归因与盲评

```sh
"$P" -B -m tools.direct_scene pose --step 401 --replay revised/direction.json --camera-only
"$P" -B -m tools.direct_scene art --step 401 --replay draft/direction.json --lock-camera
"$P" -B -m tools.render_scene pose pose-out
"$P" -B -m tools.render_scene art art-out
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/blender_scene_check.py -- mesh-check.json control-out draft-out revised-out inspection-out pose-out art-out
"$P" -B -m tools.review_scene_trials motion-test --movies --from-renders control-out draft-out revised-out
"$P" -B -m tools.review_scene_trials look-test --from-renders inspection-out art-out
```

`--camera-only` 只取摄像机并补偿灯光方位，保持基准世界灯位。`--lock-camera` 保留模型影棚、表面与相对灯角，统一换成 `--inspection` 的长焦工程机位。只复开自己刚生成的可信本地工程。复开检查器按真实三角网格发射射线，要求关键帧孔中心集合一致、出口可见比例与标称计算相差不超过 1 个百分点、包围尺寸差小于 0.03 mm。这些是演练判据，不能用作公差证明。

`quality.json` 中 `visibility` 为全轨迹的标称投影。`longest_half_exit_frames` 统计全部孔口中心无遮挡、且所有孔合计至少一半出口采样点无遮挡的最长连续帧数。每孔 305 点，忽略台面，只检查工件自遮挡。`min_minor_px` 为可见中心所对应孔口的最小投影短径近似。显示亮度跨度指主体遮罩内 P95 减 P05，边界对比指横纵跨遮罩边界的相邻亮度平均绝对差。不能据此自动认定审美胜负。

`--from-renders` 校验 2–5 个同条件渲染目录，随机分组并清理 PNG 文本与 EXIF，校验像素一致。`--movies` 仅用于镜证本机生成、已去输入元数据的 MP4。只把 `review/` 交给评审，双击其中的 `index.html` 即可离线打分并下载回执。`private-map.json` 留给组织者。手动 A–E 目录模式需自行匿名化。盲评结果不自动写回项目或变更验收状态。

## 复杂装配导演

制作实验室第 461 和 477 项可以切换汽轮机通流段与湿式球磨机。面板只生成命令，默认预览。原始设备、外景贴图、客户名称、目录与账号配置不进入通用题目。请用本机可信的工程，在仓库根目录执行，输出写到私有目录。Blender 5.3、Cycles、FFmpeg 和 ffprobe 已在 Mac 上实测。CPU 为默认设备，Metal 可显式启用。其他后端要在目标机器另测。

**输入范围**　这里有两个专用绑定器。球磨机要求编号集合、轴线、未绑定的两段筒体、参考齿形和特定拓扑一致，见 [assembly_mill.py](../../tools/assembly_mill.py)。通流段要求 21 个网格与材质分组、原始几何签名和拆检摆位匹配，见 [assembly_turbine.py](../../tools/assembly_turbine.py)。源码不附带原始项目。换设备需要另建绑定器与机位轨道，明确转轴、传动、静止参照、材质映射、干涉检查范围，并用已获许可的原件实测。不能只改物体名或跳过结构校验。

### 试用和复现

用环境变量 `FT_MILL_BLEND`、`FT_TURBINE_BLEND` 分别指定受信任的原始文件绝对路径。下例从固定参数开始，已配置模型的用户可用后面的方式替换导演稿。每条命令都使用新目录，避免覆盖旧结果。

```sh
P=.venv/bin/python
W="$(mktemp -d)"
"$P" -B -m tools.direct_assembly "$W/brief" --kind mill
"$P" -B -m tools.direct_assembly "$W/mill-plan" --kind mill --fixed
"$P" -B -m tools.direct_assembly "$W/turbine-plan" --kind turbine --fixed
"$P" -B -m tools.render_assembly "$W/mill-plan" "$FT_MILL_BLEND" "$W/mill" --motion
"$P" -B -m tools.render_assembly "$W/mill-plan" "$FT_MILL_BLEND" "$W/drive" --drive --motion
"$P" -B -m tools.render_assembly "$W/turbine-plan" "$FT_TURBINE_BLEND" "$W/turbine" --motion
"$P" -B -m tools.render_assembly "$W/mill-plan" "$FT_MILL_BLEND" "$W/original" --reference
"$P" -B -m tools.verify_assembly "$W/mill" --reference "$W/original"
"$P" -B -m tools.assembly_review "$W/review.html" mill drive turbine --reference mill original --reel
```

- `--fixed` 全程本机。也可把 `brief/prompt.txt` 交给自选模型，保存纯 JSON，改用 `--replay "$HOME/Downloads/mill.json"`。联机须主动选择 `--live --config "$HOME/Downloads/scene-provider.json"` 或 `--live --profile gpt-6.3-astra`，沿用三维导演的配置格式与回执口径。未开通的服务不会自动开通。无效 JSON 不执行，也不自动改用付费替代。模型仅决定受限参数，不能传入 Python、文件、对象名和转速。
- 摄影机沿本地指定的空间曲线运动，模型给出进度、焦距和高度偏移的四组贝塞尔控制值。逐帧烘焙视线、焦点、机位和焦距。材质节点使用粗糙度变化、细微凹凸和拉丝方向。环境使用厂房构件、窗格、发光灯具及四组面光源。`--reference` 仍做相同的机械绑定与机位，在原棚光、原表面和原展台条件下渲染。曝光也随棚景切换。要比较固定方案与模型方案，需要分别用两份导演稿渲染新版环境。
- `--drive` 是独立的教学剖示，只在球磨机工程副本中虚拟隐藏局部防护组件。汽轮机镜头展示已移出的转子，调整展示支柱与衬垫。转速是示教参数，不能据此判断实际工况。
- 可先省略 `--motion`，以 `--width 640 --samples 2` 检查三张静帧。正常默认出 1920×1080、24 采样静帧，含动画时另出 1280×720、默认 8 采样、24 fps、96 帧无声片。`--film-samples` 可单独调节。工程保存在 `scene.blend`。不从网页启动渲染，不改写源文件。

### 验证与审片

`assembly.json` 记录装配、随动件和机位。`check.json` 来自 Blender 重新打开工程，核对相位、转速、运动件与固定件、视线、焦距和焦点。`quality.json` 核对静帧、动画亮度和相邻画面变化。动画还自动生成 `contacts.json` 与 `verification.json`。若后续检查失败，已有 MP4 只能用于排查。不要仅凭视频存在判定通过。

```sh
# 仅静帧工程可追加相交检查。已生成 contacts.json 时不重复执行。
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/blender_assembly_contacts.py -- "$W/original"
"$P" -B -m tools.verify_assembly "$W/original"
blender -b --factory-startup --disable-autoexec --python-exit-code 1 -P tools/blender_assembly_coverage.py -- "$W/mill" "$W/drive" "$W/turbine"
"$P" -B -m tools.review_scene_trials "$W/blind" --from-renders "$W/original" "$W/mill"
```

- 191 个整帧和半帧时点只查指定齿轮副、转轴与固定件的三角面相交，叶列另查扫掠包围盒。没有证明整机任意时刻的实体间隙或制造公差。`coverage.json` 在第 1、49、96 帧，按 160×90 网格向可见三角面发射射线，记录各运动组最近命中数。仅适用于这两套非实例化装配的网格近似，忽略透光、反射和景深。
- 影片逐帧比对 PNG 摘要和解码缩略图，RGB 平均绝对差须小于 4/255。`--reference` 另校验同源、同设备、同几何绑定与同轨道，结果写入 `comparison.json`。离线页生成前再次复验影片。`--reel` 合辑保持 H.264 码流，逐包校验压缩数据与顺序，并核对 24 fps 时基。审片页放在各分镜目录的共同父目录内，命令中的分镜以只含英文、数字、短横线和下划线的直属目录名表示。
- 原工程、渲染路径、盲评对照表及审片工作目录都留在本机。分享任何副本前确认素材许可与脱敏范围。盲评只提供匿名 `review/`，不要附 `private-map.json`。真人意见、异机验证和工程验收均需独立记录。

## 工艺剖面与自动审片

制作实验室 461、477 可在前述装配导演下面生成第二步的本机命令。先取得两个**不带虚拟剖示、非原棚**的整机渲染目录。需要目录中的 `assembly.json`、`check.json` 和 `scene.blend`。输入专用装配的限制继续适用。工作台默认只复制命令，执行时未指定模型则使用本地规则。

### 照片和镜头

原始现场照仅供本地使用。照片清单是 JSON 数组，每条包含 `file`、`sha256`、`source` 和 `regions`。路径可相对于清单。`source` 可为 `field-photo`、`field-copy`、`video-frame` 或 `reference-photo`。示例如下，用实际文件与 SHA-256 替换占位值。

```json
[{"file":"photo.jpg","sha256":"替换为原件摘要","source":"field-photo","regions":{"drum":[0.15,0.25,0.45,0.65]}}]
```

坐标按应用 EXIF 方向后的图像归一化，顺序为左、上、右、下。避开灯具、人员、文字、水印、强反光及遮挡边缘。相对色度叠加到已有基础色和贴图上，残差与暗纹比例控制程序纹理的变化幅度。`drum`、`motor`、`ring`、`yellow` 对应筒体、电机、端环和安全黄。`ore` 仅作外观记录。单张照片无法可靠反演金属度、物理磨损深度、光谱反射或表面粗糙度。

```sh
P=.venv/bin/python
W="$(mktemp -d)"
"$P" -B -m tools.calibrate_finish "$PHOTO_MANIFEST" "$W/finish.json"
"$P" -B -m tools.process_reel "$MILL_ASSEMBLY" "$W/drum" --shot mill --finish "$W/finish.json" --render
"$P" -B -m tools.process_reel "$MILL_ASSEMBLY" "$W/charge" --shot charge --finish "$W/finish.json" --render
"$P" -B -m tools.process_reel "$POWER_ASSEMBLY" "$W/rotor" --shot turbine --render
"$P" -B -m tools.process_reel "$POWER_ASSEMBLY" "$W/steam" --shot steam --render
```

`MILL_ASSEMBLY` 和 `POWER_ASSEMBLY` 对应上节整机工程目录。仅需试片时去掉 `--render`。无需照片时同时去掉两项磨机命令的 `--finish`。默认 CPU，可显式选 `--device METAL` 等。正式片每镜 96 帧、24 fps、1280×720、默认 4 采样，可用 `--samples` 提高。优先对 640×360 预览与相位进行人工复核。必须使用新目录。

- `mill` 与 `charge` 相邻时，后者初相位继承前者 96 帧的筒体与小齿轮转角。磨球和矿块受简化提升、脱离、抛落和回流轨道约束。浆面使用边界衰减的行波。按实例中心与名义半径查包络，不计算球间接触、破碎、粒度分布或流固耦合。
- `turbine` 为移出的转子展示。`steam` 使用独立三级轴流示意，隐藏拆检组件。叶尖外侧的光迹用暖冷提示蒸汽比总焓下降，位置与色彩是图示编码。质量流量与比总焓生成各级功率，绝热稳态并忽略机械损失和高差。转速与热力教学示例互相独立。
- `initial` 包含第 1、25、49、73、96 帧。外部模型必须显式选择 `--profile gpt-6.3-astra` 或 `--config 本地配置.json`，仅接收固定任务代号、五帧的灰度和边缘统计、目标与参数边界。`--replay` 读取包含 `decision`、`diagnosis`、`controls` 的离线提案。请求前独占写入 `review-input.json` 防止误重试。无效输出拒绝执行，不允许模型运行脚本或修改几何。
- 审片统计按 320×180 SDR 缩略图计算。五帧平均亮度目标为 98–138，灰度 ≤10 的单帧区域峰值 ≤6%，灰度 ≥245 的区域峰值 ≤2%，相邻**采样时点**均值差 ≤22。均为本组试片启发式目标。候选损失需要降低，同时避免新增问题、过多边缘损失或对比度异常。可对新引入的高光或暗部问题再做一次本机保护重渲。平局保留首稿。仍有风险项的入选稿也要人工复查。技术选片不能裁决审美。
- `master` 包含入选工程、原始帧、无声 MP4、`reopened.json`、`clip.json` 和 `verified.json`。复开后核对相机、快门、灯光、旋转与关键几何。相邻帧灰度均值反向变化且两次绝对值都大于 4 时给出闪变候选。此检查无法排除局部闪烁。

### 28 秒本地合辑

```sh
"$P" -B -m tools.process_cut "$W/drum/master" "$W/charge/master" "$W/rotor/master" "$W/steam/master" --photo "$AUTHORIZED_SITE_PHOTO" --font "$PINGFANG_TTC" --dest "$W/cut"
"$P" -B -m tools.process_desk "$W" drum charge rotor steam
```

`AUTHORIZED_SITE_PHOTO` 为授权设备现场照片，`PINGFANG_TTC` 为本机 PingFang.ttc 的路径。合辑按现场照、整机、剖面、旋流分级、拆检、通流剖面和能量收支排列。分级图调用 `slurry_balance.example()` 分别核对固体和水。合成前检查工程来源、涂装与剪接处的转轴相位。按相邻时段的亮度均值平滑中间调，同时保护高光。字幕在调色之后叠加。输出解码后，以 160×90 缩略图逐帧比对编码前数据。`cut/review.json` 记录时长、来源、灰度、误差和教学计算。`工艺审片台.html` 与四个分镜目录、`cut` 同层离线打开。客户工程、原片、内部回执与审片台不可随源码分发。

## 工业精修与视觉复核

制作实验室 461、477 在装配与工艺段下方提供独立的命令面板。默认离线，复制命令不会启动程序。Blender 工程只接受本机持有且可信的来源，脚本自动运行关闭。首轮建议选三帧试片。使用本机 Ollama 时指定已安装的视觉模型名，调用走回环地址，不自动下载模型或改用云端。

### 一次新试片

在仓库根目录用 Python 3.12 环境、Blender 5.3、FFmpeg 和 ffprobe 运行。默认 CPU，Apple 芯片且已验证 Cycles Metal 可加 `--device METAL`。以下每个输出目录必须是新目录。

```sh
P=.venv/bin/python
"$P" -m tools.cinema_pass wet-preview --shot wet
"$P" -m tools.cinema_pass rotor-preview --shot rotor --source "$FT_PROCESS" \
  --device METAL --ollama "$FT_VISION" --retry
```

- `FT_PROCESS` 指向上轮 `tools.process_reel` 对应的 `master` 目录，含 `task.json`、`scene.json`、`reopened.json` 和 `scene.blend`。`drum` 对应 `mill`，`rotor` 对应 `turbine`。`wet` 使用独立算例，不读取客户图纸。
- `--mode preview` 默认出 832×468 首中尾三帧，`still` 默认出 3840×2160 中间一帧，`movie` 默认在 1920×1080 下生成 24 fps 无声 H.264。可用 `--samples` 调整单帧采样。Blender 单进程沿用 5,400 秒超时，长片高采样请先预算。日志和失败目录保留。
- `--retry` 仅用于带本机视觉模型的试片或单帧，最多追加一次。各镜独立保留 `original` 和有条件产生的 `revision`，`selection.json` 默认保留原稿。每镜输出包括可编辑的原生工程、工程复开证据、实际源帧清单和审片记录。`--replay` 仅接受图像、顺序、提示词及复核结果相符的回放文件，不能触发自动改稿。

### 三镜审片台

`PREV` 下应含上轮 `drum/master`、`charge/master`、`rotor/master`。下例不调用模型。如需模型标框，在三个 `cinema_pass` 命令上各自加入 `--ollama "$FT_VISION"`。无需视觉服务也可保留原帧与比较功能。

```sh
"$P" -m tools.cinema_pass a --shot drum --mode movie --source "$PREV/drum/master"
"$P" -m tools.cinema_pass b --shot wet --mode movie
"$P" -m tools.cinema_pass c --shot rotor --mode movie --source "$PREV/rotor/master"
"$P" -m tools.cinema_desk screening --previous "$PREV" \
  --drum a/original --wet b/original --rotor c/original
```

同目录打开 `screening/审片台.html`。左右方向键逐帧，空格播放，湿磨事件跳转到破碎后的首个采样帧。画上圆环标出两个碎片中心的屏幕投影，可能被矿浆或其他物件挡住。左侧旧版参考固定在各镜第 49 帧，右侧可切首中尾，非同机位盲测。选用 `--heroes` 时指向一个目录，其下 `drum`、`wet`、`rotor` 分别是对应 `still` 生成的 `original` 目录。4K 定帧与动画独立渲染。

### 可复核的部分

| 环节 | 实现 | 解释边界 |
|---|---|---|
| 颗粒与破碎 | 半径 1 m 截面、8 条提升条、角速度 2.25 rad/s、每秒 864 步。接触冲量、摩擦、重力、自转和不可重复的单代二分。能量超过示例阈值且碎片能放入才破碎 | 厚 0.06 m 的等面积圆盘，渲染形状为球或棱角矿石。与外景整机不同尺寸和转速。接触有数值修正，未做现场参数标定 |
| 液面 | 192 格一维有限体积浅水求解，颗粒速度单向拖动液相。逐帧保存液面、速度和质量统计 | 未扣固相排液体积，无反向浮力、三维湍流或现场流变曲线。剖面沿轴向挤出供观看 |
| 摄影 | 高窗、背光、移动反射光、有限空间体积散射、景深和快门。湿磨采用较短曝光时间 | 复开检查快门区间的四分之一帧姿态、整帧机位、轴相位，湿磨另查可见对象、液面和材质继承。厂房和材质包含美术设置 |
| 视觉审片 | 本地模型接收去元数据的 RGB 缩略图，最大 768×432。记录图像摘要、边框、九宫格及建议。亮暗框核对局部像素，意见冲突转人工 | 模型框为疑点。缺框不证明无缺陷。转子首中尾另查动叶与其它网格的三角面交对、金属度及焦平面，不能保证整个旋转周期无碰撞 |
| 合成 | 校验完整帧数、时间戳、时长、源帧与解码帧的缩略图差、8×5 分块亮度脉冲 | 规则未做运动补偿。提示应回看，未提示仍可能有细小瑕疵 |

故障挑战使用 `"$P" -m tools.cinema_challenge c/original/scene.blend challenge --ollama "$FT_VISION"`。当前挑战脚本固定使用 Metal，第 24 帧在独立 Blender 进程中生成对照、穿模、材质、失焦、过曝五个样本。每图只答一次。人工注入故障仅供诊断，不计客户验收。内部工程、自有照片、渲染图、审片记录和交付包均留在私有目录。
