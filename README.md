---
license: mit
tags:
  - technical-visualization
  - industrial-design
  - computer-aided-design
  - video-editing
  - local-first
---

# FrameTrace Studio · 镜证

把工程参数、图纸和技术资料变成可核对的三维模型、动画与技术讲解。镜证是一款本地优先的开源技术可视化 Agent。

**8.6.0-rc.2 · 源码预览**  |  [工业工程](docs/industrial.md) · [资料成片](docs/film.md) · [经验助手](docs/advisor.md) · [三家同题](frametrace/art_review/README.md) · [服务配置](docs/pipeline-registry.md)

FrameTrace is a local-first technical visualization agent. Inspect a part, turn source material into editable shots and review changes by revision. This repository contains application source code and synthetic examples. No weights are distributed.

## 本机运行

在 macOS 上准备 Python 3.12、uv、Node.js 22.14 或更高、FFmpeg 与 ffprobe、中文字体和支持 WebGL 2 的浏览器。首次安装需要网络。已安装依赖后可在本机使用三个内置示例，无需云模型密钥。

```sh
git clone https://github.com/ChrisChen667788/FrameTrace-Studio.git
cd FrameTrace-Studio
uv sync --locked --python 3.12
(cd client && npm ci && npm run build)
.venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826
```

打开 [本机工作台](http://127.0.0.1:8826/)。首次启动生成两个示例零件和一段换热原理短片，可在启动前设置 `FT_DEMO_BUILDS=manual` 改为按需生成。用 `FT_HOME` 指定项目目录。关闭服务前请等待生成任务结束。

## 第一件作品

1. 打开连接法兰，进入工业工程的孔位页，选孔 1 设为基准，再选孔 5。内置样件的孔心距应为 108 mm。
2. 在三维视图聚焦画布，按 X、Y、Z 观察三个方向。按住 Shift 反向观察，按 Home 复位。
3. 打开逆流换热原理示例，修改工况并检查受影响的镜头。在精剪页核对画面、旁白与字幕，导出成片和工程。

## 使用边界

当前面向单用户本机运行，每个项目目录只开一个服务进程。请勿将本地服务暴露到公网。图纸直接导入限镜证生成的 SVG 或参数 JSON。模型回读是标称值，实物量测与制造审核另行完成。Blender 和外部生成服务按需配置，使用第三方服务前请核对素材授权、传输范围与费用。

[MIT](LICENSE) 适用于本项目原创代码。第三方软件和素材遵循各自许可，见 [依赖声明](THIRD_PARTY.txt)。
