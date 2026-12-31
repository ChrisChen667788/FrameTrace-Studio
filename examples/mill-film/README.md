# 从转动到断键 · Wet grinding

原生 3840 × 2160，无声，24 fps，六个镜头共 720 帧。圆筒、钢球、矿团子粒元和螺栓由程序定义。使用 macOS Metal 计算着色器逐像素求交，每像素四次采样，跨约 0.34 帧积分并插值质点位置。着色使用程序化软箱光、磨损与粗糙度。这是独立技术演示，无客户资产、模型权重、实拍贴图或 CAD。早期 Blender 的短片与本例使用不同的几何和物理模型。

在仓库根目录运行，需 Python 3.12、macOS 与 Metal 设备、命令行开发工具及带 h264_videotoolbox 的 FFmpeg 和 ffprobe。参数是尚不存在的新目录。模拟可在其他平台单独运行。仅对可信程序和本机生成的示例 JSON 运行，模拟与着色器的粒元数、单位、转速及帧率必须匹配。

```sh
bash examples/mill-film/render.sh my-mill
```

| 时间 | 镜头与数据 |
| --- | --- |
| 0–4 秒 | 外部建立镜头，筒体按 2.25 rad/s 转动 |
| 4–9 秒 | 端盖和连接细节，展示接触传动的外部结构 |
| 9–15 秒 | 切入筒内，模拟时间从 0 至约 0.75 秒，8 倍慢放 |
| 15–21 秒 | 同一时间轴到约 1.5 秒，青线取 400 格中的 32 个速度向量，长度放大并限幅 |
| 21–26 秒 | 5 倍慢放回看前约 1 秒，跟拍第 24–27 号粒元，六格指示存续连接数 |
| 26–30 秒 | 返回外部，标明示例参数待标定 |

影片时长不等于物理时间。首尾为外观镜头。球簇可变形，断键不会产生质量。只有内部镜头显示模拟数据。72 个输出样点足够覆盖取景所用区间，长算例前 72 帧已做一致性检查。硬件编码、字体版本会改变成片哈希。详见[模型假设和数值验算](../../docs/production-workshop/mill-3d.md)。

The film shows a fully flooded numerical example with bonded clusters and a two-way drag term. The threshold is illustrative. Breakage, wear, illumination and equipment performance have not been calibrated against a real installation. The introductory and closing shots are illustrative exterior views. Rendering needs Metal and Apple system fonts. No generative model or remote service is used in the film.
