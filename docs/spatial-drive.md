# 第 22 项 · 空间传动与闭环复核

适用于动画校核和讲解。打开「专项复核」第 22 项，将 `spatial` 加到原有参数顶层。旧版输入仍走原平行轴流程。新版可在同一传动树组合平行轴齿轮、相交轴锥齿轮、同轴段、开口和交叉带。限固定轴机构，暂不支持行星架公转、双曲面齿轮、柔性件或任意闭环机构反求。

## 可复跑输入

在仓库根目录运行以下片段，结果只输出在终端。样例为教学参数，不对应实机。

```python
from frametrace.industrial_review import examples, run

task = examples()[22]
task["spatial"] = {
    "rpm_steps": [{"frame": 10, "rpm": 0}, {"frame": 14, "rpm": -600}],
    "meshes": {"B": {"module_mm": 1, "backlash_mm": 0, "flank": 0}},
    "guide": {"direction": [1, 0, 0], "offset_mm": 0, "axial_mm": 0},
    "rods": [{
        "a": "M", "b": "A", "local_a_mm": [3, 0, 0],
        "local_b_mm": [3, 0, 0], "length_mm": 5, "tolerance_mm": 0.01
    }]
}
report = run(22, task)
print(report["closure"], report["travel_mm"], report["rods"])
task["spatial"]["meshes"]["B"].update(backlash_mm=0.4, flank=-1)
print(run(22, task)["state"])
```

第二次运行时，换向的空行程使原来刚性闭环目标超差，结果为 `unresolved`。检查 `connections.B.knots` 可看到分数帧上的重新接触时刻。此时应重新核查来源及机械设定，保留原版动画。

## 输入与判定

- 长度统一为毫米。轴线为世界坐标下的有向向量，转动遵循右手定则。反向标注轴线时，转速符号须同步变化。传动树缺根、循环、重复轴号或额外未知参数均拒绝。首段由 `drive.rpm` 指定，后续按严格递增的零基帧号改变转速。每段恒速，允许停转和倒转。首段接触速比与 `observed_rpm` 比对。方向相反时，即使在转速容差内也要拦截。
- 同轴段为 `shaft`。开口带和交叉带分别为 `belt`、`crossed_belt`。外、内啮合为 `external`、`internal`，按两节圆半径之和或之差复算中心距。锥齿轮 `bevel` 的轴线须相交，中心点取同端节圆圆心，核对共同锥顶、轴夹角与锥距。几何校核阈值 0.001 mm 是内部数值设置。
- 每个齿轮副按从动轴号在 `meshes` 声明模数和节圆切向总游隙。角空行程等于总游隙除以从动节圆半径，单位为弧度。初始侧 `flank` 取 −1、0、1，分别表示理想跟随角减实际角等于负半间隙、零、正半间隙。按输入位移使从动件保持静止，直至某一齿侧接触。未模拟力、冲击、变形或润滑。
- `closure` 在独立求出的运动曲线之上检查比值和初相，不将约束强行写回。仅在初始帧选最近整圈，此后跟踪未折叠角度，核查所有分段端点与齿侧接触点。超过 0.1° 拒绝导出。每个可选 `rods` 约束给出两个随轴旋转的连接点，相对于各轴中心，以零角度时的世界方向表示。用两条圆弧的弦插值误差之和为连续距离估计上界。超差给出见证帧，达到细分上限仍不确定则阻断。
- `guide.direction` 与曲柄轴正交，`offset_mm` 沿轴向与导轨方向叉积的方向，`axial_mm` 沿曲柄轴。偏置滑块按连杆长度选择前向装配支路，在投影共线位置解析检查全程极值。不能整周旋转或落在奇异点的机构拒绝计算。
- `export_enabled` 只说明当前输入满足所声明的动画约束。保留 `manufacturing_approved=false` 和 `independent_acceptance=false`。没有声明的约束没有被校验。

## 复查已烘焙的球磨机

```sh
ROOT="$(.venv/bin/python -B -m frametrace.storage_profile root)"
.venv/bin/python -B -m tools.check_mill_drive "$ROOT/projects/<工程>/work/preview/frames.json" "$ROOT/projects/<复验目录>/drive.json"
.venv/bin/python -B -m pytest -q tests/industrial_review tests/advisor/test_plant.py
```

工具只读既有六镜、1,440 帧的装配矩阵和时钟，输出新文件。依 `tools/assembly_mill.py` 及 `tools/blender_fusion_project.py` 的轴心与齿数复算 164∶23 外啮合。模数 37 mm 由模型轴距推算，零齿隙用作理想对照。逐帧验证刚体旋转、轴心漂移、镜头时钟、两轴相位与速比。矩阵残差与原烘焙角比较，不能从单帧反推丢失的整圈、测得实际齿隙或认证齿面接触。源工程不随本说明分发。
