# 原配音复听与四路同稿选声

[工程复验使用说明](README.md) · 本表为开发与测试索引。编号用于查找功能，表内版本为开发目标，独立验收范围见各行末列。

| 序号 | 目标版本 | 功能 | 验证方式 | 缺口 |
| --- | --- | --- | --- | --- |
| 711 | 24.10.0 | 冻结字幕、行业读法、导演要求与句号 | test_frozen_subject、test_bad_plan 核对氟化钙读法并拦截未决缩写 | 专家核读 |
| 712 | 24.11.0 | 帧区间映射到 48 kHz 样本，按句截取原混音和干轨 | test_private_abridgement、test_fractional_windows、test_fractional_splice 复算绝对边界及回退 | 异机多时基实片 |
| 713 | 24.12.0 | 预算按分计算，保留单路上限与支出声明 | test_bad_plan、test_intake_blocks 拦截超预算、布尔值 | 真实报价和账单对账 |
| 714 | 24.13.0 | MOSS API 无参考音色请求草案 | test_no_guess 拒绝其他协议或克隆音色 | 实际服务能力和计费 |
| 715 | 24.14.0 | 检查本地 MOSS 权重和编解码器分片及历史样音 | test_local_index 拒绝越界和长度异常，archive 核对样音 | 全权重校验、重新推理 |
| 716 | 24.15.0 | MiniMax 非流式 WAV 请求与已有十六进制回包提取 | test_decoding 拒绝错误码、中途响应、链接和假头 | 实单和音色权益 |
| 717 | 24.16.0 | 即梦独立干声导入，禁止将其他平台协议直接映射 | test_no_guess 拒绝代用模型和路径音色 | 账号能力、原声导出资格 |
| 718 | 24.17.0 | 项目、用途、讲者、许可原件摘要及有效期校验 | test_intake_blocks 拒绝撤销、过期、错范围 | 权属和签署人核实 |
| 719 | 24.18.0 | 原声摘要绑定逐句转写，核对读法差异 | test_intake_blocks 检出同音异字和换源 | 识别记录真实性及听辨 |
| 720 | 24.19.0 | 整型 PCM16、24、32 单双声道导入、单声道重采样 | test_level_and_resample、test_wide_intake、test_bad_wide_audio 验证削顶和位深 | 原生高位深录音棚素材、浮点格式 |
| 721 | 24.20.0 | 过滤削顶、直流偏移、静音和声道相消 | test_acoustic_flags 注入截断、反相与偏置 | 实录噪声与混响 |
| 722 | 24.21.0 | 能量定位、保留句首尾余量，超窗拒绝 | test_level_and_resample 复算边界，test_acoustic_flags 拦截硬截 | 弱辅音和换气复听 |
| 723 | 24.22.0 | FFmpeg 双次计量，等响试听、真峰值复核 | test_level_and_resample 与 test_acoustic_flags 校验增益超峰 | 母带调音 |
| 724 | 24.23.0 | 四路缺件、跨任务、相同 PCM 与疑似重编码录音不进入盲评 | test_reencoded_copy_blocks_ballots、test_similarity_shift_and_padding 复核延时、变增益和极性 | 变速、复杂混响和现场误报率 |
| 725 | 24.24.0 | 随机 A–D 盲号，去源文件元数据和价格 | test_each_provider_can_win 检查匿名页面与导出名 | 自由文案泄密复核 |
| 726 | 24.25.0 | 离线试听页，席位反序配对，收听后导出票据 | test_stalemate 检查单票与不平衡席位 | 跨浏览器与真实听众 |
| 727 | 24.26.0 | 排除利益冲突，错读优先，清晰度和自然度依次比较 | test_invalid_votes 拦截关联身份，test_each_provider_can_win 覆盖任一路胜出 | 真人盲评、身份核验 |
| 728 | 24.27.0 | 重读原件和试听副本，撤销失效选票 | test_end_to_end 换掉试听 WAV 和推进授权日期 | 可信时间戳和签票 |
| 729 | 24.28.0 | 单句旁白干轨补录预览，其他区间原样保留 | test_splice_and_repair 检查双声道、哈希与相邻有声区 | 整片音色连续性 |
| 730 | 24.29.0 | 保存替换前样本与摘要，自动演练撤销 | test_splice_and_repair 篡改回退数据应失败，原件逐字节恢复 | 异机交接 |
