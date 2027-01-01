# 湿式球磨机 · 六镜头 Metal 预演

用同一份 Blender 导出的装配网格、镜头和模拟缓存快速检查运镜。输出为 macOS Metal 栅格化预演。材质来自导出参数与程序纹理，环境光、阴影、景深和运动模糊为近似效果。Cycles 画质需另行核对。

## 复现

在仓库根目录执行。需要 macOS、Metal、Xcode 命令行工具、FFmpeg 和项目 Python 环境。先把 `X` 设为**已挂载的外置盘项目目录**。输入由 `tools/blender_fusion.py` 导出，`review/geometry.json` 由 `tools/blender_fusion_project.py` 复开核验生成。以下命令使用新目录，保留历史记录。

```bash
set -euo pipefail
: "${X:?需要外置盘上的项目目录}"
test -f "$X/work/preview/frames.json"
test -f "$X/review/geometry.json"
out=$(mktemp -d "$X/review/take.XXXXXX")
export TMPDIR="$out"
bash examples/fusion-preview/build.sh "$out"
FT_DEPTH="$out/depth-1-1440.jsonl" "$out/preview" "$X/work/preview" 3840 1 1440 \
  2>"$out/render.log" | ffmpeg -n -v error -f rawvideo -pix_fmt rgba \
  -s 3840x2160 -r 24 -i pipe:0 -an -c:v libx264 -crf 17 -pix_fmt yuv420p "$out/silent.mp4"
.venv/bin/python -B examples/fusion-preview/join.py \
  "$X/review/geometry.json" "$out/depth-1-1440.jsonl" "$out/fusion-qc.json"
```

预演参数依次为输入目录、宽度（320–4096 且为 16 的倍数）、首帧（1 起）、帧数。固定 16∶9，标准输出为连续 RGBA8 帧，日志写入标准错误。可指定少量帧检查镜头，片段首帧会重置运动矢量。合并程序只接受完整六镜头记录。深度文件默认在输入目录内，使用 `FT_DEPTH` 可精确指定新路径。

## 数据与检查范围

- `static.bin`、`drum.bin`、`drive.bin`、`shell.bin` 是无索引三角网格。每顶点依次含世界坐标、法线、线性 RGB、金属度、粗糙度，11 个小端 float32。外壳跟随筒体旋转，剖视时局部裁切。
- `frames.json` 按帧给出相机世界矩阵、筒体和传动相对矩阵（行优先）、镜头参数和剖视状态。三组剖视含 48 个矿石粒元、6 个磨球。矿石轮廓在接触球内做视觉切削，物理接触半径仍遵从模拟。流场镜头另含 24 × 48 个表面点与 32 条流向矢量。
- 每帧从不透明深度缓冲区按 64 × 36 网格采样，使用相机投影与 0.025–115 米裁剪面恢复欧氏距离，忽略未命中点。透明液面和流向箭头不写深度。记录的是渲染时的几何证据，无法覆盖编码、字幕、调色或透明图层的遮挡。
- 外景投影 7 个筒体与 6 个传动轴锚点。首个不透明命中属于预期装配组才记为可见。内景投影 54 个粒元中心，结合粒元图层 ID 和球面前缘距离估计可见性。距离容差向前 3 mm、向后取 6 mm 与半径 45% 中的大值，容纳视觉切削。相邻粒元深度相近可能误计。零可见需逐帧看图检查遮挡和锚点布置。
- `join.py` 按帧号、镜头名和主体数交叉核对。外景必须明确提交空的 `min_gap_m`，只有 720 帧内景参与物理间隙统计。间隙已除场景缩放系数，位置与尺度误差保留场景米制。报告给出两份输入的 SHA-256、每镜头和每帧统计及异常位置。输入必须来自同一次导出，摘要只标识收到的文件，不能证明两份文件同源。
- 退出码 2 表示输入或写入失败。退出码 1 表示已拦截失去深度、目标全出画或遮挡、几何偏差超过 0.01 mm、接触压入超过 7 mm 等异常。退出码 0 仍需查看 `status` 和 `issues`。镜头内相邻帧的深度中位数变化超过 35%、可见率或投影率变化超过 40 个百分点需复核。切点重置连续性比较。所有阈值仅用于本例，报告不含模型推理、人工签收或制造认证。
