# 在工业讲解里使用 ACE Music v1 Flash BF16

镜证提供可选的 [ACE Music](https://acemusic.ai) 本地配乐工序。默认保持净声，原有授权素材与用户自行配置的接口不变。模型生成、分镜复核和成片核对是三个独立动作。该入口只做本机试听，不发付费订单，不上传讲稿，不启动 UE，不更新现有影片。

## 操作

1. 在「制作管线 → 管线设置 → 配乐」选 **ACE Music v1 Flash BF16** 并保存。若选择整片委托、禁配乐或禁用该端点，先复核项目规定。禁联网和禁外发允许使用本地推理。旧目录若将同名 ID 占给私有服务，保留旧绑定，不能当作内置 ACE 调用。
2. 用「快速前往」搜索 `ACE Music`，或进入「专项复核 → 数据与讲稿 → 配乐节拍与源轨」。核对第 60 项的时长、镜头、对白区间和素材清单。演练示例只作格式参考，不要把示例当成项目授权。输入 10–180 整秒、40–200 BPM、0–2147483647 的种子和单行描述。例子可用「工业设备工艺讲解，稀疏的木质敲击声、柔和低弦和电子脉冲，给普通话解说留出空间，平缓收束」。
3. 明确点击「本机生成」。首次完整校验约 13.6 GB 权重，同一服务进程在文件标识、大小及时间戳不变时复用核验结果。生成阶段上限 20 分钟，不含预检和首次权重校验。任务运行中禁止并发混音或生成。关闭页签不能保证停止推理，回到原修订后用「重新检查」查找候选。相同请求按项目、修订、模型版本、权重版本和输入摘要查找已有回片。需要新候选时换种子。
4. 载入试听，确认无意外人声、过强节奏或明显旋律干扰。BPM 是提示词和节拍网格的**目标**，未测出真实拍点。可校准偏移帧。核实音乐和成片的授权范围，填写授权方代号，确认两项授权后写入第 60 项。声明不等于许可原件，不附带人声或开放分轨转授权。已入库候选即使拔盘仍能在同一项目修订中复听、混音。项目归档、授权撤回和版本变化会阻断访问。
5. 导入与目标等长的单声道 PCM16 WAV，8–48 kHz，最多 18,000,000 字节。核对对白出现的区间，24 fps，起帧计入、结束帧不计，最多 500 段。选择 0–48 dB 的闪避衰减。先对照原声，再试听混音。移除配乐仅还原净声输入，合同规定必须配乐时裸对白不作交付。修改输入后重新复核，不覆盖原件。
6. 需要检查最终封装是否换轨时，另存试听混音，原样封装到 MOV。在第 69 项「母带与配乐复核」填写混音播放器下方的**样点 SHA-256** 和实际影片合同。仅比较 48 kHz 双声道 PCM24 小端原样音轨。WAV 文件摘要还包含容器头，与样点摘要不同。填入摘要后，AAC、无音轨、错声道或换轨都会列为异常。留空则沿用普通母带核验。当前第 69 项内联文件约 24 MB 以内，较长片段需独立分段核验。核对画面、净声、音乐、混音及术语听辨后，再另走交付审查。

## 这台电脑实测要等多久

一台 32 GB M1 Max 用外置模型盘在系统高负载下生成 30 秒配乐，首次完整请求约 21 分 21 秒。其中文件预检与完整权重核验约 5 分 40 秒，其余包含分阶段推理、等待与回片检查。期间有一次短暂停顿。这是单次观察，不能据此推算不同硬件或长片的速度。长时间无回片时先看任务状态与剩余空间，避免重复发起请求。相同输入已通过服务重启后的回片复用检查。

## 保存与离线复核

生成一次试听混音后，分别保存「配乐源轨 WAV」「试听混音 WAV」「混音回执 JSON」，并保留原始旁白。回执仅含模型标识、权重版本、时长、请求与计划摘要、各轨文件摘要和两份立体声样点摘要。回执和音频请保存在受控项目目录。可断开模型盘，用安装了镜证的电脑在仓库根目录复核。

```sh
.venv/bin/python -B -m frametrace.score receipt.json score.wav preview.wav --dialogue dialogue.wav
```

上述文件名换成实际另存的名字，按回执、配乐、混音的顺序传入。缺旁白时可去掉 `--dialogue dialogue.wav`，结果会显示 `dialogue_checked=false`。只读取指定文件，不启动推理、不连接工作区。文件或样点比对不符时返回非零状态。`matched=true` 仅说明文件与所给回执一致。回执没有数字签名，需独立保管，无法单凭回执判断模型来源、许可、内容或客户验收结果。

## 版本联查

**第 75 项 · 逐环节自选 API**　将下面的 JSON 载入专项复核，可单独核对已部署的本地执行端。示例对应实测安装版本。`1200` 是生成阶段超时秒数，`price=0` 表示本地路径没有云端订单报价。只读操作不会启动推理。`metadata_checked` 只说明安装元数据通过读取，仍需核对版本与 `issues`。此处的 `weights_verified`、`inference` 均为假。

```json
{
  "cap": 0,
  "stages": [
    {
      "stage": "music",
      "adapter": "local-ace",
      "model": "ace-music-v1-flash-bf16",
      "version": "0.2.0",
      "timeout": 1200,
      "parallel": 1,
      "enabled": true,
      "price": 0
    }
  ]
}
```

**第 89 项 · 许可与声音时限**　试听混音下方「许可核对」可下载待填工作单。`score_receipt` 关联本次混音，`permits` 中两条声明分别对应配乐、旁白。逐条对照原件核对 SHA-256、`regions`、`from`、`days`、`revoked`、`export` 和 `track`。起始日计入有效期，起始日加有效天数当天已经失效。工作单默认禁止导出、许可停用。`assets` 填使用地区 `region` 和两条轨道共同的排队、复核、导出日期 `queue`、`review`、`export`，日期使用 YYYY-MM-DD。`outputs` 默认只列混音 `mix`。需独立轨时，配乐另加 `music` 或旁白另加 `voice`，对应的 `track` 必须有独立许可。导入工作单后核查 `issues` 与 `recheck`。

**第 97 项 · 交付清单**　将填妥的第 89 项输入放入 `score_rights`，将第 69 项从成片回读的 `mix_pcm_sha256` 填到外层同名字段。不可直接用原回执代填。复核会重算两轨许可并核对成片样点。失败时不列候选，通过后仅在 `candidates` 列出所选音频文件的摘要。这条路径不生成 ZIP、不上传、不签收。日期、原件、地域和成片回读均需独立核对，离线声明不能证明来源。原有示例项目交付入口保持不变。

## 本机部署

适配 Apple 芯片 Mac、FFmpeg、ffprobe 和具备 `sandbox-exec` 的 macOS。沿用可信安装的 [上游生成入口](https://github.com/ACE-Music/ACE-Music-V1-Flash/blob/main/acemusic/generate.py)。从镜证安装目录启动前可指定以下变量。也可将同一绝对路径以单行 UTF-8 存在 `~/.config/frametrace/ace-home`，权限建议 0600。环境变量优先。不要将部署路径或原件放进项目导出包。

```sh
export FT_ACE_HOME="$HOME/Models/ACE-Music-V1-Flash"
.venv/bin/python -B -c 'from frametrace.score.runtime import installation; print(installation().version)'
```

- `source/` 下需有 `pyproject.toml` 与 `acemusic/generate.py`，`runtime/bin/python` 对应已安装 MLX、mlx-lm 和 mlx-dspark 的解释器。模型与分词器在 `models/`，`tmp/` 需可写。macOS 的本机工作区保存候选 WAV 与回执，需要避免内盘占用时将 **FT_HOME** 指向该外盘上独立的镜证工作区。切换工作区不会自动迁移旧工程。
- [模型清单](../frametrace/score/weights.py)锁定[官方权重快照](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/tree/24af681c6be59f85cca8213a898de2e0b854ea04)。LM、循环层、草稿模型、DiT 和解码器各按发布件全文比对。LM 明确使用 `--target models/lm --backend mlx --lm-backend mlx --bits 16 --staged`。BF16 指 Flash 权重组合及 LM 路径，不指 WAV 位深或每个算子的精度。源轨输出为 48 kHz 双声道 24 位 PCM。为减轻慢速外盘触发 Metal 超时的风险，镜证通过上游提供的两个 Python 执行入口，在各自独立进程内对权重执行同步读取。MLX 用 CPU 加载张量，再交给 GPU 推理。不会修改外盘上的模型源码。生成时关闭网络并隔离临时目录，不主动下载权重，不允许通过浏览器提供程序路径、任意参数、歌词或参照歌曲。
- 触发器只接受镜证本机工作台的明确请求。只读复核、安装目录访问或模型文件存在都不能证明真实推理。回执缺失、生成提前结束、回片超时、轨道被替换、声道静音或过载均不得当成成功。请检查 SSD、释放内存、换种子或重新核准片段时长。不自动补静音、换模型或切换云端。
- FFmpeg 对完整双声道回片和对白分别测量。配乐基准响度至多为对白响度减 6 LU，按标注区间增加 0–48 dB 闪避，进入 10 ms、恢复 20 ms。必要时同比例衰减以预留真峰余量，试听混音不得高于 −1 dBTP。源轨和净声均不改写。最终目标响度仍由第 69 项合同指定。

## 本机接口与记录

路径前缀为 `/api/score/{pid}/{v}`。写入须有 `x-frametrace: local` 和 `Content-Type: application/json`。浏览器不接触本机绝对路径或凭据。

| 方法 | 相对路径 | 输入与输出 |
|---|---|---|
| GET | 空 | `selected` 管线选择、`ready` 静态预检、原因及同版未撤回的回执。预检不读全量权重。 |
| POST | `/generate` | `{"prompt":"Quiet original industrial documentary underscore","seconds":30,"bpm":96,"seed":42,"confirm":true}`。返回来源、请求摘要、文件摘要、样点数、实测指标和复用状态。 |
| GET | `/jobs/{ident}` | 浏览器通过 `POST /generate?background=true` 启动，202 回执带本机任务 ID。查询返回运行秒数、完成回执或失败原因。页面重新打开后按 `active_job` 找回进行中的任务。只保留当前服务进程最近 32 次任务状态，重启服务后从已完成源轨重新选择。 |
| GET | `/track/{sha256}` | 本机预览 WAV。载入后再次检查文件摘要。只对同项目同修订可用。提供试听就意味着本机用户可以访问音频字节，界面的另存限制不构成 DRM。 |
| POST | `/mix` | 使用完整的第 60 项输入，附真实 `dialogue.wav` Base64 和 `music.grant`。后端重新生成计划，不能凭客户端自填增益计划混入其他音轨。响应包含 `X-Score-LUFS`、`X-Score-DBTP`、`X-Score-SHA256`、`X-Score-PCM-SHA256` 和 `X-Score-Receipt`。 |

本机工作区 `workspace.sqlite` 中 `score_tracks` 保留单条配乐与回执，`score_events` 记录本机生成、失败、复用及混音摘要。配乐模块不在这些表中保存提示词原文或旁白文件。用户在专项复核里编辑或另存的 JSON 可能含完整旁白，应按项目保密规则处理。`submission=false` 表示没有远端提交。`independent_acceptance=false` 表示需要另行验收。

[ACE Music](https://acemusic.ai) 的模型权重适用[单独的社区协议](https://huggingface.co/ACE-Music/ACE-Music-V1-Flash/blob/main/LICENSE)，本仓库不随附权重、商业许可或音频素材。对外提供工具、承接客户项目或上线托管服务前，应依据实际协议复核署名、商业适用范围、服务限制和成品权利。配置后按[本地复验说明](batch-review.md)另行记录结果。
