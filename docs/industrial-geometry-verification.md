# 基准回读、斜面与运动复核

请先运行 `.venv/bin/python -B -m frametrace.storage_profile root`，在该卷的 projects 下指定新的输出位置。以下验证仅检查本机实现，所有记录保持未签收。

## 15 · 从六视图反求四个三维点

X209 在原有投影残差之外，将六张图上的 A、B、C、D 标记分别逆变换到世界轴。每个坐标有四个观测值。按每毫米像素数的平方加权，可减小低分辨率视图的影响。每个观测先将其像素允许误差折算为毫米区间，四个区间无交集时标出具体点和轴，避免把单张图的偏移直接平均掉。反求的坐标、位移向量、六条基线、手性提示和每次观测都写入 `datum-audit.json` 的 `pixel_readback`。反求位置不依赖设计坐标，偏差与手性才使用设计基准。反求退化或存在矛盾时，镜像提示为 null。

```sh
nice -n 18 .venv/bin/python -B -m tools.check_datum_blender \
  --blender /Applications/Blender.app/Contents/MacOS/Blender --out "$NEW_DIR"
```

实测由生成的 160×100×6 mm 面板重新打开 STEP 和 GLB，复查 39 个尺寸项。Blender 5.3.0 通过 GLB 读出 2,834 个顶点，使用单线程 CPU Cycles、正交相机和不受外观影响的发光标记生成四组六视图。每组检查 24 个投影点。

| 扰动 | 超限点 | 最大偏差 | 结果 |
|---|---:|---:|---|
| 原样 | 0 | 0 px | 待复核 |
| B 沿 X 移 0.5 mm、D 沿 Z 移 −0.5 mm | 8 | 2 px | 阻断 |
| 标记位置在 X 轴上反射 | 12 | 640 px | 阻断并提示手性变化 |
| 标记 X 坐标放大 5% | 12 | 16 px | 阻断 |

故障注入改变的是场景标记位置，原 STEP 和 GLB 均未损坏。标记采用包围盒比例构建的四个虚拟基准，未测试实拍遮挡、透视镜头、畸变、对称实物镜像识别或客户图纸公差。

## 19 · 倾斜剖切面与整椭圆

工业复核第 19 项沿用既有参数。额外传入 `normal` 时将切面固定在 (0, 0, z_mm)，法向量按单位化处理。未传入时保留原水平切面入口。程序先检查网格闭合、几何接触和可定向性，再对共享边插值拼环，与 OCCT 直接求交的完整椭圆核对中心、长短轴、周长、面积及漏环。SVG 以切面内两条正交轴显示网格和真实剖面。青色为外轮廓，橙色为通孔，红色为未配对网格。

斜面投影到 XY 后，圆柱的交环成为圆。检查每条线段上端点与垂足的最大径向偏差，再除以单位法向的 Z 分量绝对值，得到抬升回斜面的保守距离上界。相切、截断端面、与通孔轴平行、经过网格顶点、退化或不闭合时拒绝求值。支持平行于 Z 的圆柱通孔与圆板，尚不支持局部切入端盖、任意自由曲面和倾斜钻孔。

```sh
nice -n 18 .venv/bin/python -B -m tools.oblique_sections "$NEW_BENCH" --benchmark
nice -n 18 .venv/bin/python -B -m tools.oblique_sections "$NEW_DIR" --input "$DESIGN_JSON"
```

输入示例

```json
{
  "design": {
    "part":"Disc", "radius_mm":24, "depth_mm":40, "z_mm":19,
    "holes":[{"x":-5,"y":2,"radius_mm":2}],
    "tolerance_mm":0.05, "wall_guard_mm":1, "teaching_mesh":null
  },
  "normals":[[0.1,0.2,1],[-0.2,0.05,1],[0.06,-0.24,1]]
}
```

`teaching_mesh` 可填 X204 索引网格，传 null 时使用相同设计的 OCCT 网格。20 件参数样件含 0 至 4 个通孔，三种斜面各测一次，60 个截面共 180 环，匹配 180 环。准备后调用 `SectionProbe.section` 计算的 P95 为 17.77 ms，最大 19.91 ms。首次构建和闭壳检查用时 0.069 至 3.753 秒。前者不含 UI、网络及文件写入时间，无法据此签收界面拖动性能。另用独立构造的 48 边柱检查弦高上界、缺孔、超差、薄壁、开口和顶点退化。

## 26 · 两件凸体的连续平移

```sh
nice -n 18 .venv/bin/python -B -m tools.convex_sweep "$PAIR_JSON" "$NEW_REPORT_JSON"
```

输入包含 `bodies` 两个对象，各有代号 `id` 和 X204 格式的 `mesh`。关键帧 `keys` 按严格递增的整数 `frame` 排序，`poses` 以部件代号为键，值含 `translation_mm` 三维平移和零值 `angle_deg`。另填 `clearance_mm`、两件合计位置误差界 `uncertainty_mm` 和投影轴预算 `budget`，完整参数示例见 `tests/industrial_review/test_convex_sweep.py` 的 `example()`。

对面法线和两实体的边叉积逐一求相交时间区间，再求交集。输出有理数帧、接触或穿透、入口分离轴和接触支撑顶点。正间隙和不确定度合并后按投影方向向上取整，若只能确认扩张后的投影重合，则输出未决。每件不超过 128 个顶点、256 个面，超出计算预算、非凸、旋转或壳无效时均保留待复核区间。未支持旋转凸体、自由曲面或全装配连续求交。独立测试家族采用同形单位四面体，对照正负坐标偏移量的解析和式，169 例中 108 分离、24 相切、37 穿透，结果和帧区间均一致。该家族为算法对照，不构成客户验收。

## 15 · 不放置标记物的实体复查

用前述 X209 样件目录的 `part.glb` 和 `part.step`，另选尚不存在的 `VISIBLE_DIR`。运行需要 Blender、OCP、Pillow、NumPy。该测试直接导入面板并渲染受光实体。观察帧中没有虚拟基准标记。STEP 内核独立回读孔轴、孔径和外轮廓，依据已知正交镜头投影到透明底 RGBA 成片，使用 alpha 覆盖率度量实体和开孔。

```sh
nice -n 18 .venv/bin/python -B -m tools.check_visible_panel \
  "$NEW_DIR" "$VISIBLE_DIR" --blender /Applications/Blender.app/Contents/MacOS/Blender
```

`render.json` 记录渲染设备和几何数据，`visibility.json` 逐帧绑定图片、STEP 和 GLB 摘要、轮廓偏差及每个可见孔的测量结果。首轮为 5 px/mm、1024×768、单线程 CPU Cycles、2 采样。实物几何控制使用参数样件。平移和镜像作用于网格对象，孔位偏移直接修改副本的 562 个孔壁顶点，遮挡由位于面板前方的真实三维方块产生。原文件不变。

| 文件 | 实测 | 可得结论 |
|---|---|---|
| front、back、left、right | 4 张外轮廓在限，穿孔均记为 edge_on | 只核对外形，不能推断通孔数量 |
| top、bottom | 共 10 个孔心最大误差约 0.087 px | 可见轮廓与圆孔匹配 |
| translated | 平移 2 mm，5 个孔心位移 9.958–10.005 px | 整片错位被拦截 |
| hole_shift | 只移动 H02 1.6 mm，实测 8.045 px | 外轮廓不变时仍可定位局部偏移 |
| covered、partial | H01 可见开孔面积比约 0%、13% | 都被拦截，无法区分遮挡与缺孔，不报告假孔心 |
| symmetric | 镜像后外轮廓和孔位仍重合 | 手性保留未验证，必须配合非对称基准 |

输出为局部诊断。1.5 px 边界容差、至少 6 px 孔半径、88%–112% 面积范围为当前像素算法的试验值。局部不完整、混入背景或轮廓不符时拒绝输出稳定孔心。诊断依赖透明背景、孤立孔、已知相机与轴向矩形面板。现场照片、任意材质的遮挡分类、无透明通道的压缩视频、透视成片与独立量测均未通过此试验验证。对称镜像不能仅凭这些轮廓确认。
