# 镜证 · 工程镜头集

本页收录 16 件本地演示素材。校验摘要、像素尺寸和帧数见 [lab-media.json](lab-media.json)。与项目的 MIT 许可及本说明一同保留。

## 法兰和管板

- 工坊 401 和 404 使用内置参数生成教学几何。法兰外径 120 mm，6 个螺栓孔。管板尺寸为 120 × 100 × 8 mm，4 行交错排布，共 12 孔。几何来自同一工件的同一份 STEP 和 GLB。这里没有制造认证。
- 四张法兰静帧和两张管板静帧均以 Blender 5.3、Cycles Metal、32 采样渲染为 1920 × 1080。移除附加文件信息后，逐图核对 RGB 像素保持一致。图中的金属是程序化外观。
- neutral 为中性参照，first 为初稿，reveal 为相机约束放宽并复审后的轴向观察，side 为低机位展台方案。拍摄条件有差异，不能据此评定模型的优劣。封面可见孔心数取自几何检查。
- 两段法兰运镜各 72 帧，1280 × 720、24 fps、6 采样。保留视频流，移除额外封装信息。封面与运动镜头独立渲染。

## 数值动画

- cyclone 展示旋流分级，120 帧。固体流量 40 = 28 + 12，水流量 60 = 12 + 48，单位均为 kg/s。
- steam-energy 展示理想稳态、绝热、忽略高差与机械损失的三级膨胀示例，96 帧。示例轴功率 240 + 220 + 200 = 660 kW。
- 只截取程序绘制的图表时段，单独编码并移除音轨、章节及原始封装信息。用相同教学参数独立重绘并逐帧检查。将画面缩至 160 × 90 后比较，每帧各色通道的平均绝对误差最大为 2.30 / 255（旋流分级）和 1.79 / 255（蒸汽能量）。此指标检查片段对应关系。
- 四个 GIF 均取自对应的无声 MP4，560 × 316，约 8 fps。插图和动画仅供理解工艺逻辑，不代表真实运行工况。

# FrameTrace · Engineering in motion

The collection includes six 1080p stills rendered with Blender 5.3 Cycles Metal, two diagrams extracted from the clips, four silent 720p MP4s at 24 fps and four 560 × 316 GIF previews. The separate product renders use 32 samples, while the moving parts use six. Each view of a part shares the same geometry. The cameras and lighting differ, so these views are not a controlled model ranking.

The cyclone and steam clips are schematic examples. The diagrams were regenerated from their teaching parameters and checked frame by frame at 160 × 90. Neither process example establishes real plant performance. See [lab-media.json](lab-media.json) for checksums and dimensions. Retain this note with the project MIT license.
