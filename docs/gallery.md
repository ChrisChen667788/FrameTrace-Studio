# 实机画廊 · Studio in action

[简体中文](../README.md) · [English](../README.en.md) · [工坊操作手册](production-workshop/README.md) · [复验范围](batch-review.md)

下面使用随附的法兰、逆流换热和独立湿磨算例。点击任意一张静帧查看高清原图。工作台截图采自 macOS 上本机运行的 Chrome 159，原样保留采集时的 RC2 界面标识。湿磨画面是程序生成的独立工程。

## 新增 · 三维湿磨、程序化材质与复核

[![六个 4K 镜头](../assets/studio/shots.jpg)](https://chrischen667788.github.io/FrameTrace-Studio/lab/)

[逐段播放](https://chrischen667788.github.io/FrameTrace-Studio/lab/) · [技术假设](production-workshop/mill-3d.md) · [多尺度材质试片](production-workshop/surface-study.md) · [复算代码](../examples/mill-film/README.md) · [镜头合集](https://chrischen667788.github.io/FrameTrace-Studio/showcase/)

[![球磨机与汽轮机转子的原制作路径、审片与独立实验](../assets/studio/workflow.svg)](https://chrischen667788.github.io/FrameTrace-Studio/lab/workflow.png)

原片的整机和转子基于非公开资产。这里保留制作方法，另行制作了可公开的独立样件和数值演示。新例的流体双向交换仅指拖曳项，下方早期湿磨片仍是单向近似。视觉盲测只公开聚合结果，不提供原工程、对照图或模型权重。

## 01　核对零件 · Geometry

先转动模型，再选孔位核对位置。画面由 34 张操作截图串联，以 6 fps 展示操作顺序。

![Rotation, graphite shading and wireframe](../assets/studio/workbench-orbit.gif)

| 连接法兰 · Workbench | 石墨材质 · Materials |
| --- | --- |
| ![三维工程视图](../assets/studio/01-workbench.png) | ![石墨材质](../assets/studio/02-graphite.png) |
| 第 3 孔的坐标与直径 · Dimensions | 示例工程接收单 · Drawing intake |
| ![孔位核查](../assets/studio/03-dimension.png) | ![图纸接收](../assets/studio/04-tools.png) |

## 02　从数据到画面 · Process

在「制作实验室」选择工坊 421，运行并打开图表预览。修改回水回收比例，比较补水量。工坊 477 可生成本地精修命令。生成命令与实际运行的步骤分开，执行前请复核设备和输出目录。

| 回水与补水 · Process chart | 湿磨精修命令 · Render setup |
| --- | --- |
| ![尾矿回水](../assets/studio/11-plot.png) | ![命令预览](../assets/studio/13-cinema.png) |

[![Wet grinding · 第 36 帧原生 4K](../assets/studio/wet-mill-4k.jpg)](../assets/studio/wet-mill-4k.jpg)

画面使用平面颗粒碰撞、阈值破碎、一维浅水和示意性纵深。该算例并未使用外部工程。流体对颗粒没有反向作用，不能用于选型、产量预测或制造签发。已安装 Blender 与项目依赖时，可从项目根目录生成三张预览，用未占用的目录接收输出。

```sh
.venv/bin/python -B -m tools.cinema_pass preview-mill --shot wet --mode preview --device CPU
```

## 03　逐镜精剪 · Timeline

![Counterflow · 内置换热教学片六秒节选](../assets/studio/counterflow.gif)

| 第三镜头 · Preview | 锁定讲稿 · Source locks |
| --- | --- |
| ![监看](../assets/studio/06-monitor.png) | ![原文与旁白](../assets/studio/07-timeline.png) |

![Four tracks for shots, objects, narration and sources](../assets/studio/14-track-editor.png)

The screenshots are local browser captures of built-in examples. Playback is silent. The 4K still is a procedural Blender render. The editor sequence illustrates the interaction order and does not measure real-time performance.
