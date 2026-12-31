# 用试片检查涂装、磨损与油膜

适合先确定漆面层次、再绑定整机。试片从左至右为筒体、电机、端环和安全黄。固定机位、灯光、样本数和随机种子，保留原材质与叠层后的成对画面。试片使用独立圆柱，不包含客户工程。

## 无需照片的试片

从仓库根目录启动独立 Blender 后台进程。需要一个尚不存在的输出目录。工具会在该进程内重建场景。

```sh
blender --background --factory-startup --disable-autoexec --threads 1 \
  --python-exit-code 2 --python tools/surface_study.py -- \
  /tmp/surface-demo --render --wear 0.5 --oil 0.48
```

- `before.png` 与 `after.png` 使用 Cycles CPU 单线程、固定种子 17、12 个样本、CPU OpenImageDenoise，分辨率为 640 × 360。去掉 `--render` 可以只验证节点。
- `coupons.blend` 保存生成后的试片工程。工具重新打开它，检查四个材质输入通道和两张遮罩，再生成 `surface.json`。只有渲染图而没有检查报告时不能判定复开成功。
- 分别将 `--wear` 或 `--oil` 设为 0 可以隔离各自的影响。两者都为 0 时仍有微表面细节。与完全未叠层的原材质比较，请看 `before.png`。

## 本机授权照片

按[照片和镜头](README.md#照片和镜头)准备已获许可的原图和选区。以下命令先根据清单重新核对图像字节与颜色空间，再使用新生成的本机参数。不要接收陌生来源生成的标定 JSON。

```sh
.venv/bin/python -m tools.calibrate_finish "$MANIFEST" "$PRIVATE/appearance.json"
blender --background --factory-startup --disable-autoexec --threads 1 \
  --python-exit-code 2 --python tools/surface_study.py -- \
  "$PRIVATE/coupons" --finish "$PRIVATE/appearance.json" --role drum --role motor --render
```

可重复传入不同的 `--role`。省略该参数时必须具备四组涂装参考。程序不会把筒体参考挪用到电机，也不会将矿石选区用于机械漆面。照片、清单、参数、节点副本及渲染结果都只留在授权范围内。原图未嵌入试片，但节点值仍包含从照片提取的统计特征。

## 接到本地镜头

在已经审查过的 Blender 后台脚本中导入下方函数，手动指定设备对应的材质槽。先保存源工程，再在独立副本中绑定。需要复用同一涂装时，可缓存返回的材质并赋给多个已核对的槽位。

```python
from frametrace.surface_study import apply_surface

original = slot.material
candidate = apply_surface(original, role="drum", finish=None, wear=0.35, oil=0.25, scale=1)
slot.material = candidate
# 撤销时使用 slot.material = original
```

`finish` 可传经过校验的本机标定字典。已有同类照片染色节点时保留原染色，不重复上色。对于来源不一致、重复叠层、表面未连接或不是直接连接的 Principled 着色器，工具会报错。调整参数时从原材质重建。仅使用程序化参数时另可指定 `steel`。如果多个对象共享网格，改写数据级材质槽也会影响其他对象。需要局部对比时请先把目标槽关联到对象。

## 读懂三层变化

| 观察位置 | 节点表现 | 调整和复核 |
|---|---|---|
| 大面积高光 | 物体局部 Z 轴方向拉长的噪声生成油膜，降低粗糙度、压暗底色 | 检查反光是否连续。油迹沿模型空间运动，不模拟重力或时间演化 |
| 涂层中景 | 独立磨损遮罩显露浅灰金属，改变局部金属度与抛光程度 | 查看节点组输出 Wear mask 和 Oil mask，分别和原始涂装比较 |
| 近景细纹 | 高频扰动叠加原粗糙度和凹凸法线，不改动网格 | 检查斜视角的细纹与闪烁。粗糙度限定在 0.045–0.96 |

默认三个噪声尺度为 2.5、34、310。使用对象坐标，`scale` 是模型局部坐标中每米所对应的单位数。以毫米建模时传 1000。对象存在非均匀缩放时需先在工作副本检查实际纹理密度。

照片只提供色度和亮度残差的参考。暗纹可能来自积尘、投影或传感器噪声。它会限制磨损遮罩阈值，不决定油迹，更不能推导真实磨损深度。当前没有标定相机位姿、反射率、表面法向或三维网格。需要实测时另行采集带尺度基准、色卡、受控光源和重叠视角的照片，用独立视角核验几何与外观。
