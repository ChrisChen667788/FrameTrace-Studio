# 现场测量、矿样筛析与破碎试验

[工程复验使用说明](README.md) · 本表为开发与测试索引。编号用于查找功能，表内版本为开发目标，独立验收范围见各行末列。

| 序号 | 目标版本 | 功能与增量 | 验收与测试定位 | 仍缺证据 |
|---|---|---|---|---|
| 551 | 21.0.0 | 本机原件清单、类别约束、摘要钉住与重复文件拦截 | A `test_inventory` 验证替换、重复、链接和目录回溯 | 资产归属和采集人员核签 |
| 552 | 21.1.0 | PDF 按物理页检索唯一引文，保留页文本摘要和偏移 | A `test_pdf_anchor` 拒绝重句、错页及缺词 | 竣工图、版本签章 |
| 553 | 21.2.0 | 对齐设备表和工艺页直径、长度、装机功率、设计筛点，区分工作内径 | A `test_nominal_is_not_measured` 对照毫米、米和异值 | 内衬厚度与实际工作尺寸 |
| 554 | 21.3.0 | EXIF 方向校正后记录投影跨度，有尺时传播端点和尺长误差 | A `test_pixels_and_scale_bounds` 检查无尺、错面、越界、区间 | 同平面尺、镜头校正记录 |
| 555 | 21.4.0 | 独立视图量测区间和检修测量交集，输出逐视图偏差 | A `test_reconcile_and_mismatch` 拦截重复视图及不匹配复核单 | 独立检修实测和校准凭证 |
| 556 | 21.5.0 | 不可读铭牌只存取景框，可读时双人转录比对设计功率 | A `test_plate_region_and_independent_transcription` 检查设备、功率、读者 | 清晰整机铭牌与序列号对应关系 |
| 557 | 21.6.0 | FFprobe 读取短片实际 PTS、分辨率与时基，逐帧核对解码数 | A `test_packet_timing` 及 `test_decode_tracking_and_dual_zones` | 原始采集时钟和完整未剪片 |
| 558 | 21.7.0 | 手持暗区质心跟踪，沿左右两侧提取动态色差信号 | A `test_decode_tracking_and_dual_zones` 真实编码再解码，校验越界 | 反光、遮挡与强振动样本 |
| 559 | 21.8.0 | 加窗谱峰、竞争频率、半段漂移和双侧交叉复核，只报表观节拍 | A `test_periodicity_quality_gate` 拒绝平坦、两侧冲突 | 独立频闪测量和混叠排查 |
| 560 | 21.9.0 | 原始时基、每转标记数和同步转速计三份记录绑定后才计算差值 | A `test_rpm_requires_primary_clock_and_meter` 拦截衍生片及改数 | 同窗测速、原片与标记数清单 |
| 561 | 21.10.0 | 干筛 CSV 严格列名，验证降序筛组、底盘、初重和回收限差 | B `test_sieve_mass_and_pan` 及 `test_reject_invalid_dry_sieves` | 天平和筛具校准、样品原表 |
| 562 | 21.11.0 | 每行核对批号、样号、取样点、工况时间窗与分析方法 | B `test_no_sample_substitution` 拦截混样、湿基和无时区记录 | 交接链和代表性取样说明 |
| 563 | 21.12.0 | 以回收干重求累计通过率，按筛孔对数内插 D10、D50、D80 | B `test_percentile_bracket_and_plateau` 保留平台范围、拒绝外推 | 各目标两侧实测筛孔 |
| 564 | 21.13.0 | 设计筛点和旋流器溢流实测对比，区分命中、插值与缺失 | B `test_single_point_and_passing` 和 `test_design_comparison` 验证单筛不可推 P80 | 同工况溢流代表样 |
| 565 | 21.14.0 | 同批平行分样按原始质量合并，拒绝重复样号和异筛组 | B `test_split_samples_are_mass_weighted` 对照不等重分样 | 缩分与平行样记录 |
| 566 | 21.15.0 | 配对破碎给料与产品，计算 F80/P80、共同筛点差值 | B `test_matching_feed_and_product` 验证异批、跨窗与物流反向 | 同批给排料配对、停留时间校核 |
| 567 | 21.16.0 | 单次落锤理想势能、单位干质量能量和指定初始粒级十分之一通过率 | B `test_impact_protocol_and_units` 拒绝错样、异重、非实测筛点 | 单次冲击及传递能量实测 |
| 568 | 21.17.0 | 同协议、同初始尺寸多能级重复试验均值、标准差和单调性复核 | B `test_replicates_and_monotonicity` 拒绝反转或平行样不足 | 不少于三个能级的重复实矿试验 |
| 569 | 21.18.0 | 同批独立留出，分段线性预测、绝对百分点误差和最大限差 | B `test_independent_holdout` 阻止训练泄漏与越界外推 | 同批独立留样及跨批泛化 |
| 570 | 21.19.0 | 按依赖顺序执行、证据摘要复验、报告防覆盖和缺口清单 | A `test_cli_replay_and_changed_evidence`、B `test_full_lab_replay` 实测篡改拦截 | 独立原件复核及异机签收 |
