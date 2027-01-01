# 镜证 8.6 RC4 · 逐帧复验与工业演示

[交互展厅](https://chrischen667788.github.io/FrameTrace-Studio/rc4/) · [故障对照](https://chrischen667788.github.io/FrameTrace-Studio/rc4/inspect.html) · [复现方法](../examples/rc4/README.md) · [素材摘要](../assets/rc4/SHA256SUMS)

## 更新从哪里看

| 使用场景 | 可以动手做的事 | 边界 |
|---|---|---|
| 方案工程师核对装配 | 导入单实体 STEP、检查孔壁和名义间隙，沿指定轨迹搜索首次接触 | 试配不替代制造计量，遇到求解预算用尽需继续复核 |
| 动画师解释湿磨过程 | 从同一时刻复算冲量、能量残差、断键事件，再看粒子聚集与轨迹差异 | 公开示例是简化工况，未标定真实矿样 |
| 剪辑师修改局部 | 用机位清单发现串镜，按变更区间检查 FFV1 像素和 PCM 样点 | 七帧串镜为主动注入。这里不包含全片商业母版 |
| 导演检查亮度跳变 | 对照前后帧、运动补偿、参考和差异图，按帧对导出意见 | 本页示例采用平面深度及静止法兰。动态遮挡与运动补偿需用独立场景检验 |
| 项目负责人验收 | 切换工程目录，检查测试路径，导出本地待办 | 索引和标记不产生签收或对外发布 |

## 三组动态验证

三段视频均为无声、1920 × 1080、24 fps、6 秒。剪辑使用计算输出加注解和慢放，GIF 为轻量预览。每组可在[公开代码](../examples/rc4/)中重新生成原始计算结果。

### 湿磨慢放 / Wet mill · slow motion

240 个流体粒子、48 个矿粒和 6 个磨球。将 1/6 秒计算窗口慢放至 6 秒，记录 29 次断键。 [MP4](../assets/rc4/coupling.mp4) · [GIF](../assets/rc4/coupling.gif) · [定帧](../assets/rc4/coupling.jpg)

[![湿磨慢放](../assets/rc4/coupling.jpg)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/)

### 法兰与检具 / STEP · first contact

10 mm 初始间隙，设定横移速度 20 mm/s。首次接触在 0.500 秒，越界后可查看干涉体积。 [MP4](../assets/rc4/clearance.mp4) · [GIF](../assets/rc4/clearance.gif) · [定帧](../assets/rc4/clearance.jpg)

[![法兰与检具](../assets/rc4/clearance.jpg)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/)

### 局部变暗诊断 / Frame inspection

仅调暗法兰，保持检具和背景不变。72,543 个跟踪点中 98.6% 超过阈值。此比例描述注入区域。 [MP4](../assets/rc4/inspection.mp4) · [GIF](../assets/rc4/inspection.gif) · [定帧](../assets/rc4/inspection.jpg)

[![局部变暗诊断](../assets/rc4/inspection.jpg)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/)

## 性能与测试记录

- [三轮实测](../examples/rc4/timing.json)复用 720 个源帧，建立 10,000 个逻辑片段、120 万个时间线帧位。每轮从空的应用缓存开始。分散 300 次查询均未命中，邻近 2,000 次中 1,980 次命中。逐帧核对返回的 RGB 摘要。
- 分散查询中位数为 0.575–0.634 ms，P99 为 33.82–48.22 ms。邻近查询中位数为 37.2–38.7 µs，P99 为 10.38–16.59 ms。建索引耗时 1.66–3.60 秒。CPU 取像和代理解压之外的时间另计。
- 同机同时运行其他计算，时间波动明显。这个样本无法推导万路独立 4K 解码、桌面端到端延迟或相对上个版本的提升比例。
- 在 macOS 的公开候选源码上复测 1,823 项指定 Python 回归和 130 项前端测试，零跳过。Python 环境保留 Starlette 测试客户端弃用提示。另核对中英文展厅的三种视口、全部 28 张操作图及动图切换、三段视频播放与两组对照。浏览器窄屏为模拟，不等同触屏真机。

## 画面索引

操作画面来自本机浏览器。逐帧页播放已有的[公开 30 秒湿磨影片](https://chrischen667788.github.io/FrameTrace-Studio/lab/)，不计入三段新增视频。应用页中的编号用于定位开发项。截图与素材采用仓库 [MIT 许可](../LICENSE)，不包含客户文件、原始照片、语音或权重。

### 逐帧看片 / Frame review

- [传动与齿圈 · Drive and ring gear](../assets/rc4/review-gear.png)
- [筒内流动 · Inside the drum](../assets/rc4/review-flow.png)
- [矿团连接断开 · Bond fracture](../assets/rc4/review-fracture.png)
- [单帧定位 · Find a frame](../assets/rc4/review-frame.png)
- [装配全景 · Full assembly](../assets/rc4/review-mill.png)
- [镜头收尾 · End frame](../assets/rc4/review-finish.png)
- [操作回放 · 拖动审片 · Scrubbing a shot](../assets/rc4/review-scrub.gif)

### 表面检测 / Surface checks

- [亮度对照 · Wipe comparison](../assets/rc4/compare.png)
- [差异图 · Difference map](../assets/rc4/heat.png)
- [未注入故障的对照组 · Clean control](../assets/rc4/control.png)

### 制作工坊 / Production tools

- [摄影机与精修 · Camera and finishing](../assets/rc4/workshop-director.png)
- [传动节圆 · Pitch circles](../assets/rc4/workshop-drive.png)
- [干矿分配 · Ore distribution](../assets/rc4/workshop-mill.png)
- [逆流换热 · Counterflow exchanger](../assets/rc4/workshop-heat.png)
- [泵与管网 · Pump and piping](../assets/rc4/workshop-pump.png)
- [输送工况 · Belt conveyor](../assets/rc4/workshop-conveyor.png)
- [液压缸行程 · Hydraulic cylinder stroke](../assets/rc4/workshop-hydraulic.png)
- [轨道运镜 · Dolly motion](../assets/rc4/workshop-rail.png)

### 复验与交接 / Engineering checks

- [错机位注入 · 七帧串镜 · Injected faults · seven wrong frames](../assets/rc4/engineering-alert.png)
- [操作回放 · 筛选与标记 · Filter and mark](../assets/rc4/stage-tour.gif)
- [流固耦合 · Coupling checks](../assets/rc4/stage-coupling.png)
- [实体装配 · Solid inspection](../assets/rc4/stage-precision.png)
- [局部回剪 · Media conform](../assets/rc4/stage-playback.png)
- [切镜复验 · Cut review](../assets/rc4/stage-finish.png)
- [待复核清单 · Review queue](../assets/rc4/stage-pins.png)
- [装配核查 · Assembly audit](../assets/rc4/engineering-assembly.png)
- [差量交接 · Incremental handoff](../assets/rc4/engineering-delivery.png)
- [420 px 窄屏模拟 · 420 px browser viewport](../assets/rc4/mobile-stage.png)

[回到项目](../README.md) · [复验手册](cg/README.md)
