<p align="center"><a href="docs/showcase.md"><img src="assets/frametrace-hero.png" alt="FrameTrace · 镜证 — a dimensioned flange, three anonymous candidates and a four-track edit" width="100%"></a></p>

<p align="center">
  <a href="https://github.com/ChrisChen667788/FrameTrace-Studio/actions/workflows/ci.yml"><img alt="Studio checks" src="https://github.com/ChrisChen667788/FrameTrace-Studio/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-67dbc7?style=flat"></a>
  <a href="https://github.com/ChrisChen667788/FrameTrace-Studio/releases"><img alt="Source preview 8.6.0 RC4" src="https://img.shields.io/badge/source_preview-8.6.0_rc.4-8dcaff"></a>
</p>

<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a>　 /　<a href="#本机启动">本机启动</a> · <a href="docs/showcase.md">操作图解</a> · <a href="https://github.com/ChrisChen667788/FrameTrace-Studio/releases/download/v8.6.0-rc.2/FrameTrace-heat-exchanger.mp4">24 秒样片</a> · <a href="CONTRIBUTING.md">参与开发</a></p>

# 镜证 FrameTrace Studio

**把设备参数和技术资料做成能核对、能改稿的三维模型与讲解视频。**

镜证是面向工程师、技术方案团队和动画制作者的本地开源可视化 Agent。客户改了一处工况，你可以沿着原文找到对应的镜头、检查计算和旁白，再生成新修订。几何尺寸、模型、镜头、旁白和知识依据分别保存，便于交接。

## 新版实测 · 先看镜头，再查数据

[![法兰亮度对照 · 打开交互示例](assets/rc4/compare.png)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/inspect.html)

**为什么只有法兰变暗，中心检具没变？** [拖动对照线](https://chrischen667788.github.io/FrameTrace-Studio/rc4/inspect.html)，切到「差异图」，再看 F3–4 的正常对照。演示只把 F2 的法兰 RGB 乘以 0.21。72,543 个跟踪点中有 98.6% 超过变暗阈值。这个比例描述受影响的区域。

| 湿磨 · 断键慢放 | STEP · 检具何时碰壁 |
| --- | --- |
| [![湿磨短窗慢放](assets/rc4/coupling.gif)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/) | [![检具试配](assets/rc4/clearance.gif)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/) |
| 240 个流体粒子、48 个矿粒和 6 个磨球，在 1/6 秒的试算中记录 29 次断键。 | 给定 10 mm 间隙和 20 mm/s 横移速度，实体试配在 0.500 秒首次接触。 |

**改一段镜头，如何知道改对了？** 将改动范围单独导出为 FFV1 与 PCM，在回剪时逐帧、逐样点核对。附带的机位表检查还能定位时长相同的错镜头。[查看七帧错机位的注入示例](assets/rc4/engineering-alert.png)

[![时间线逐帧审片](assets/rc4/review-gear.png)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/)

**一万片段的取帧实测**　用同一段公开教学片的 320 × 180 代理搭建 10,000 个逻辑片段。在本机后台有负载时测量三轮，分散取帧中位数 0.575–0.634 ms，P99 为 33.82–48.22 ms。RGB 缓存峰值 7.91 MiB。计时不含屏幕显示或全分辨率解码。[复跑方法](examples/rc4/README.md) · [三轮原始数据](examples/rc4/timing.json)

[**打开新版展厅**](https://chrischen667788.github.io/FrameTrace-Studio/rc4/) · [37 份素材索引](docs/rc4.md) · [按功能复验](docs/cg/README.md) · [RC4 源码和离线展厅](https://github.com/ChrisChen667788/FrameTrace-Studio/releases/tag/v8.6.0-rc.4)

## 从转动到断键 · 30 秒三维湿磨演示

[![观看球磨机三维演示](assets/studio/poster.jpg)](https://chrischen667788.github.io/FrameTrace-Studio/lab/)

[分段播放与盲测结果](https://chrischen667788.github.io/FrameTrace-Studio/lab/) · [4K 无声原片](https://github.com/ChrisChen667788/FrameTrace-Studio/releases/download/v8.6.0-rc.3/FrameTrace-Mill-4K.mp4) · [制作架构图](assets/studio/workflow.svg) · [另看 16 件工程素材](https://chrischen667788.github.io/FrameTrace-Studio/showcase/)

6 个磨球撞击 12 组矿团，镜头跟随其中一组，观察连接在什么时候断开。三维粒元和满筒单相流体双向交换拖曳冲量。影片含慢放与回看，断键阈值为示例值，未按实机标定。[在 Mac 上复算并渲染](examples/mill-film/README.md)。此独立算例随主分支更新，原 RC3 压缩包保持不变。

## 查看工业工作流

[实机画廊](docs/gallery.md) · [基础](docs/production-lab/README.md) · [进阶](docs/production-plus/README.md) · [工坊](docs/production-workshop/README.md) · [本机复验说明](docs/batch-review.md)

[![湿磨计算截面，点击查看 4K 定帧与工作台](assets/studio/wet-mill-4k.jpg)](docs/gallery.md)

这张定帧来自可独立复现的湿磨教学算例。打开工坊 **421** 试算回水与补水，在 **477** 选择湿磨截面并复制精修命令。工坊提供 450 个基础、进阶与专项示例。模型、旁白、知识依据和镜头可以分别核对。

| 旋转模型与切换材质 | 逆流换热讲解节选 |
| --- | --- |
| [![三维视图](assets/studio/workbench-orbit.gif)](docs/gallery.md) | [![教学动效](assets/studio/counterflow.gif)](docs/gallery.md) |

| 想先做什么 | 从这里开始 | 可以检查什么 |
| --- | --- | --- |
| 看懂设备部件 | [连接法兰参数](examples/industrial/flange.json) · [尺寸图](examples/industrial/flange.svg) | 8 个孔、孔径 11 mm，1 号与 5 号孔心距 108 mm |
| 讲清一段工艺 | [逆流换热与四轨精剪](docs/showcase.md#改一镜) | 在同一时码核对镜头、对象、旁白和依据 |
| 选一张合适的配景 | [三家同题](frametrace/art_review/README.md) | Codex Image、Seedream、MiniMax 共用委托，匿名评分，平局保留原稿 |
| 找到合适的制作流程 | [经验助手](docs/advisor.md) | 核对矿业设备转向、电力用量、金融流程或数据片中的统计口径 |

## 本机启动

建议从 macOS 开始。准备 Python 3.12、[uv](https://docs.astral.sh/uv/)、Node.js 22.18+ 或 24 LTS、FFmpeg 和 ffprobe、中文字体及支持 WebGL 2 的浏览器。首次安装需联网下载依赖。**体验内置样例无需模型密钥。**

```sh
git clone https://github.com/ChrisChen667788/FrameTrace-Studio.git
cd FrameTrace-Studio
uv sync --locked --python 3.12
(cd client && npm ci && npm run build)
.venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826
```

打开 [127.0.0.1:8826](http://127.0.0.1:8826/)。首次启动会准备两件零件和一段短片。可在启动前设置 `FT_DEMO_BUILDS=manual` 按需生成，用 `FT_HOME` 指定独立工作目录。出现问题请看[本地排查步骤](docs/showcase.md#启动排查)。

## 第一件作品

在「连接法兰 → 工业工程 → 孔位」选孔 1 作基准，再选孔 5。将 108 mm 与图上分度圆直径对照。聚焦三维画布后按 `X`、`Y`、`Z` 切换观察方向，按 `Home` 回到默认机位。

[![连接法兰的标称尺寸和三维视图](assets/workbench.png)](docs/industrial.md)

打开「逆流换热原理 → 精剪制作 → 四轨剪辑」，在同一帧检查屏幕数字、讲稿和推导。将工况变化保存在新修订里，复核后再交付。

[![四条轨道在同一播放头位置上的对应关系](assets/timeline.png)](docs/film.md)

## 部署与能力范围

- **本地优先**　一个工作目录只开一个服务进程。仅绑定本机回环地址。多用户上线前需另行设计身份与隔离。不要公开本机端口。
- **可换服务**　[工序和端点配置](docs/pipeline-registry.md)区分本机、内网和云端。外部生成需另配连接器、授权和预算。此仓库提供应用源码与合成样例，不附模型权重或云服务额度。
- **工程复核**　[工业工程](docs/industrial.md)可读镜证 SVG 和参数 JSON。示例按标称值校验。任意扫描图自动建模、实物精度与制造签字均需另行验证。
- **交接**　[资料成片](docs/film.md) · [双人复核](docs/handoff.md) · [服务回执](docs/meter-recovery.md) · [版本记录](CHANGELOG.md) · [安全报告](SECURITY.md)

[MIT](LICENSE) 适用于项目原创代码。第三方软件及素材各自遵循原有许可，见[依赖说明](THIRD_PARTY.txt)。
