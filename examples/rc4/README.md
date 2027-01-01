# RC4 · 三个可复算的工业演示

演示直接运行镜证的湿磨求解、实体接触和画质检查代码。输入是本目录构造的理想几何和数值初值，无需现场材料、模型账户或 Blender。源码预览提供原始数据、STEP 试件和可交互的离线对照页。宣传短片另加了镜头、图例及慢放。

## 本机运行

在源码仓库根目录使用已安装项目依赖的 Python 3.12。完整演示还需要 NumPy 和支持 C++17 的本地 `c++` 编译器。以下用 POSIX shell、uv 和临时项目目录举例。输出目录必须尚不存在。已设置项目存储卷时，改在该卷的 `projects` 下指定新目录。

```sh
out="$PWD/rc4-example"
PYTHONPATH=. uv run --with numpy python -B examples/rc4/reproduce.py "$out"
```

打开输出的 `demo.html`，第一组为亮度故障，第二组为正常对照，可拖动分割线，切换差异图或导出本地意见。只需要前两个数值实验时，可以省去 NumPy 和编译器。请另选空路径。

```sh
PYTHONPATH=. uv run python -B examples/rc4/reproduce.py "$PWD/rc4-numbers" --numbers-only
```

| 演示 | 输入与方法 | 本机参考结果 |
|---|---|---|
| 湿磨回放 | 从模拟 1/6 秒重启至 1/3 秒，取 240 个流体粒子、48 个矿粒和 6 个磨球。流体时钟 1,920 Hz，固体时钟 15,360 Hz。 | `spin.json` 含 321 个采样时刻、29 个断键事件。短片将这 1/6 秒放慢显示。 |
| 法兰试配 | 生成 9 孔环板与检具，写出并重读两个 STEP 文件。中心孔直径 66 mm，检具直径 46 mm，轴心以 20 mm/s 横移 1 秒。 | `stroke.json` 含 97 个采样位置，以及独立于采样精度的首次接触搜索。首次接触 0.500 秒，终点重叠体积约 8,089.18 mm³。 |
| 画面对照 | `plate.cpp` 按相同几何参数在固定机位绘制偏移 4 mm 的试件。将 F2 的法兰 RGB 乘 0.21，检具与背景保持不变。F3、F4 都无故障。 | `qa0.json` 建议复查，`qa1.json` 未触发。以 640 × 360 检测，示例机器上跟踪约 7.25 万个法兰像素，其中约 98.6% 越过变暗阈值。 |

粒子半径与液体点样式仅用于演示，断键不等于实测破碎。法兰试配使用无公差理想刚体，穿入后的体积说明干涉程度。画面对照用平面深度和静止场景，不能验证运动重投影。部件边缘降采样会影响个别监看点，编译器、机器和依赖版本也可能产生末位差异。以上结果不能用作制造认证、工业性能指标或客户验收。

## 复跑代理取帧 / Repeat the proxy benchmark

Download the MIT-licensed [public mill film](https://chrischen667788.github.io/FrameTrace-Studio/lab/mill.mp4) as mill.mp4. This command uses FFmpeg, ffprobe and Python 3.12. Use an empty output path. The script checks the clip digest, creates a 320 × 180 proxy and verifies returned RGB values against expected source frames.

```sh
PYTHONPATH=. uv run --locked python -B examples/rc4/seek.py "$PWD/mill.mp4" "$PWD/seek-results"
```

十万个以上的帧位可以引用相同片源。该算例将 720 帧重排为一万段，每段 120 帧。每轮重建索引、清空应用缓存并进行 300 次分散读取和 2,000 次局部读取。代理建立、核对输出摘要及屏幕显示不计入单次取帧。P99 取升序耗时列表零起点的 floor(0.99 × N) 索引，边界附近受冷缓存影响明显。发布所附 [timing.json](timing.json) 是有后台负载时的三轮单机记录。不同平台和负载的结果会有差异。
