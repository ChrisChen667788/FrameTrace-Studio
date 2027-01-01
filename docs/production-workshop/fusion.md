# 湿磨装配工程与六镜头回读

本例接管上一轮的可信球磨机装配，在 Blender 中保留装配、厂房、材质、灯光和传动，用 3D 颗粒缓存替换静态球床。可以单独打开生成的工程、逐帧检查、编辑材质和重渲。演示使用受控的本机母工程与照片统计，项目代码不分发这些输入。普通 CAD、任意球磨机文件和通用流体缓存尚不适用。

## 一次完整重建

使用 Blender 5.3 和项目 Python。先按[外盘说明](external-storage.md)验证当前工作区，设置可信的母版路径、已有校验值和本机生成的四类材质统计。不要从未核对过的文件自行生成期望值。可复用经核对的已有缓存。下方示例在外盘生成新算例。

```bash
set -eu
python=.venv/bin/python
base=$("$python" -B -m frametrace.storage_profile root)
export TMPDIR="$base/tmp"
test -f "$MASTER" && test -f "$FINISH"
job=$(mktemp -d "$base/projects/wet.XXXXXXXX")
"$python" -B -m tools.mill_3d "$job/input.json" --frames 288 --strain 0.006
"$python" -B -m tools.fusion_pass --master "$MASTER" --sha256 "$EXPECTED_SHA256" \
  --finish "$FINISH" --cache "$job/input.json" --blender "$BLENDER" --out "$job/assembly"
export X="$job/assembly"
```

省略 `--out` 时，已配置的仓库会分配新的外盘工程目录并打印路径。无外盘配置时须明确指定新目录。构建以禁自动执行模式打开可信文件，失败时保留诊断日志。输入不被原位修改。不要对不受信的工程仅依赖自动执行开关。

| 层次 | 数据或操作 | 核验 |
|---|---|---|
| 原始数据 | `physics/input.json`，见[三维湿磨](mill-3d.md) | 预设检查、粒元顺序、前 45 个快照及断键事件一致 |
| 时间映射 | `physics/ticks.json`，内景 720 帧来自 694 个独立的 3,840 Hz 积分时刻 | 0–0.64 s、0.18–0.80 s 和 0.50–1.80 s，重放时刻不重复计算产率 |
| 液面 | `physics/surface.json`，见[液面模型](mill-surface.md) | 与原始数据绑定，逐帧读取形态键顶点，流向来自满筒流场 |
| 画面 | `work/preview/frames.json`，镜头入口为 1、241、481、721、961、1201 | 相机、焦距、焦点距离、粒元中心与半径、传动比和剖面可见性 |
| 原生工程 | `work/湿磨装配.blend` | 新开 Blender 进程核对 1,440 帧，记录到 `review/geometry.json`。工程只包含画面动画。旁白、混音、字幕和图形层在合成环节追加 |
| 预演 | [Metal 装配预演与逐帧深度](../../examples/fusion-preview/README.md) | 同帧号合并视线深度与实际几何。此处用 Metal 不透明物体的第一命中深度，不能代替 Cycles 渲染的 Z 通道或 CAD 干涉验证 |
| 视觉复核 | `tools.cinema_review` 在授权的本机端口读取图像并评审，`tools.fusion_review` 复核输入、帧号、深度及已有回执 | 只提示人工检查，任何模型输出或几何通过均不增加签收次数 |

## 独立材质细化和实渲

```bash
"$BLENDER" -b --factory-startup --disable-autoexec "$X/work/湿磨装配.blend" \
 --python-exit-code 2 -P tools/blender_fusion_finish.py -- "$X/work/湿磨装配-材质细化.blend"
"$BLENDER" -b --factory-startup --disable-autoexec "$X/work/湿磨装配-材质细化.blend" \
 --python-exit-code 2 -P tools/blender_fusion_project.py -- "$X" render 3840 16 836
```

上面的命令使用 Metal 加速 Cycles。对照试验请用两个独立输出目录，以免覆盖同名帧。细化版在接触球内切削出矿粒表面，为磨球引入粗糙度和氧化斑变化，不修改 54 个刚性粒元的中心轨迹。碰撞计算仍使用柔性球形接触，矿团由四个黏结球组成。材质参数参考四组实拍取色并加入程序磨损，无法替代现场摄影测量、实测反射率或磨损量。

在镜头 3–5 中，半径 1 m、轴向长 1 m 的算例沿筒体中段放大 1.935 倍。图中的外部机械演示转速、内部数值转速和重放时间是不同量。流体为单相满筒 D3Q19，粒元与格点交换动量。另算的液面起伏不回馈碰撞、浮力和流场。内景按局部计算域理解，不能用于定量选型。原始软接触间隙以仿真米为单位，工程回读误差以场景米为单位。自由落体的瞬间会被单图模型误认为悬浮。模型框与整帧最小间隙不可直接一一对应。

## 合成与复核约定

1. 每镜头 10 秒，24 fps。保留三路 48 kHz 立体声分轨和一条混音，混音与分轨不要重复叠加。本机试音须在对外发行前更换。字幕用 `python -B tools/fusion_titles.py "$X/audio/narration.srt" "$X/work/titles"` 生成稀疏透明图形层，保留其时间戳。
2. Metal 原生画幅为 3840 × 2160。色彩采用 BT.709，轻调对比度与饱和度。用 FFmpeg 以预演为主输入，透明层用 `overlay=alpha=straight:format=yuv420`，叠加后合入单独混音。用 ffprobe 逐帧计数并核对音视频时长。黑场、冻结、响度检查均不能替代人工通看。
3. 审片回执按 ext、int、hall、cycles 及可选 variant 分组，对应电影的外景、内景以及 Cycles 基础版外景、内景和细化版内景。第一帧编号为 1，十个电影样点对应帧号见 `tools/fusion_review.py`，PNG 依次名为 `review/picture/01.png` 至 `10.png`。已有模型回执存放于 `review/vlm-组名.json`。六张基础和三张细化定帧均使用 1280 宽度。执行 `python -B -m tools.fusion_review "$X" --finish` 复核已生成的回执，使用 `finish/review/geometry.json` 确认材质变体的轨迹相同。回执未签名，必须保留受信来源和人工复核。
