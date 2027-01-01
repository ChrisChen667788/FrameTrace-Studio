# 镜证 · Release notes

## 8.6.0-rc.4 · 从装配试配到逐帧复验

- **实体试配**。用 STEP 边界实体核对孔位、材料厚度、间隙与运动时的首次接触，区分几何包络重叠和实际干涉。
- **湿磨计算**。从同一状态重启，按不同时间步对照相间冲量、能量残差、颗粒聚集与断键。固体轨迹收敛和矿样标定仍待验证。
- **局部回剪**。对齐帧号、源入点和音频样点，按变更区间输出无损片段。修复提交移源后仍读旧帧、变更重放、AAC 短尾、输出路径冲突和 MKV 毫秒时基取整问题。
- **逐部件质检**。以装配深度和刚体运动比较生产帧与参考帧，排除遮挡与跨件插值。新增连续黑白帧回归、差异图、离线批注和无故障对照。
- **本地复核**。可选外盘工作区、逐帧审片、按功能检索测试、导出未签清单。新增三组可复算演示和 37 份素材。单机回归覆盖 1,823 个 Python 用例和 130 个前端用例。

[新版展厅](https://chrischen667788.github.io/FrameTrace-Studio/rc4/) · [公开样例](examples/rc4/README.md) · [更新详解](docs/rc4.md)

源码预览。设备原件、音色、权重与现场数据不随包分发。实体试配和湿磨演示采用理想或设定条件，尚未完成制造验证、跨物理设备交接和独立商业验收。

## 8.6.0-rc.3 · 工业可视化源码预览

[实机画廊](docs/gallery.md) · [制作实验室](docs/production-lab/README.md) · [进阶](docs/production-plus/README.md) · [工坊](docs/production-workshop/README.md)

- 在三组制作目录中查找 450 项示例任务，分别保存输入、输出、来源和复核状态。离线安装也保留 232 个工具的分类与检索入口。
- 用独立湿磨算例查看颗粒碰撞、破碎与浅水近似。用本机 Blender 生成预览、静帧和动画。精修面板提供可复核的本地命令。
- 核对影片分辨率、图像摘要、场景与历史对照。视觉模型的意见需要人工复核。
- 撤回原始媒体后重新核对派生附件。复开工程后维持剪辑字段顺序。图表载入后重新定位至可见区域。

适用范围为本地源码体验与二次开发。示例、自动化测试与预览发布均不代表客户验收、跨机验证或制造认证。第三方模型、商业素材和远端服务需另行配置与授权。

## 8.6.0-rc.2 · First public source preview

首次公开源码预览。适合单用户本机体验与二次开发。

- 通过参数化法兰和面板练习 STEP 回读、GLB 预览与孔位核对。
- 用技术资料组织分镜，在四条轨道上核对镜头、对象、旁白和知识依据。
- 从矿业、电力、金融和数据片案例进入经验助手，查看命中理由及所需材料。
- 同一场景保留三家候选，先核验约束、匿名评分，再决定是否应用到原镜头。
- 支持按工序登记服务，在执行前复核传输与费用边界。

[操作图解](docs/showcase.md) · [开发验证](CONTRIBUTING.md) · [本机安全说明](SECURITY.md)

**Scope**　This is a local source preview. Manufacturing certification, hosted multi-tenant operation, third-party billing and head-to-head quality rankings are outside the validated scope. The video is an intentionally silent export of the included heat-exchanger example.
