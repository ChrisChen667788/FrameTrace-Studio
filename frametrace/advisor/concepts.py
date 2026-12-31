"""Paired subject and intent patterns. One isolated domain noun is insufficient."""

import re

# At least two signal groups. All patterns are reviewed literals, never user regexes.
GROUPS = {
    "plant_evidence": (
        "实装|同系列|机壳|外壳|样本|同型|该型号|实物|同款|铭牌|厂商|厂家",
        "里头|里面|现场|设备|选厂|矿区|照片|示意|证据|确认|机型|装的",
    ),
    "plant_photos": (
        "底片|相机|图册|照片|相片|图像|参考图",
        "同号|目录|内容|撞|重名|编号|同名|去重|重复|同一张|同一幅|一张",
    ),
    "plant_scale": (
        "单位|比例|标注|长宽高|尺寸|测量|长度|缩小|放大",
        "blender|轴|扁|图纸|标尺|倍|导入|毫米|厘米|英寸",
    ),
    "plant_winding": (
        r"三角面|三角片|网格|面片|壳体|闭合壳|闭壳|单壳|多边形|曲面|(?<![a-z])(?:mesh|stl|obj)(?![a-z])",
        "内外|朝向|翻转|反了|方向|(?<!方)法向|法线|绕序|面朝[里内外]",
    ),
    "plant_datum": ("基准|对齐|定位点|导出|左右", "颠倒|镜像|反了|坐标|偏移|反转|错位"),
    "plant_archive": (
        "材质|贴图|依赖|库文件|外链|纹理",
        "丢|缺|搬|拷|粉|另一台|没|打包|漏|离线",
    ),
    "plant_slurry": (
        "进料|出料|矿浆|浮选|尾矿|精矿|底流",
        "水和|和水|干料|含水|固含|水量|固液|浓度|矿量|收支|进出|平衡",
    ),
    "plant_circuit": (
        "磨机|旋流器|分级|粗选|扫选|磨矿|工艺|管线",
        "回去|送回|返|回到|箭头|顺序|闭路|循环|接错",
    ),
    "plant_section": ("剖|切开|切面", "内部|平面|相交|设备|形状|模型|几何|截面"),
    "plant_trace": (
        "颗粒|粒子|单粒|一粒|矿石|矿粒|一滴|矿浆",
        "路线|盯着|顺着|第.{1,6}帧|画出|轨迹|跟踪|跟随|走向|沿着|路径|示踪",
    ),
    "plant_screen": (
        "筛孔|筛子|振动筛|筛分|筛网",
        "粒径|大小|颗粒|分流|走向|落|过筛|哪边",
    ),
    "plant_drive": ("齿轮|传动|联轴|齿数", "速|转|方向|快慢"),
    "plant_disc": ("滤扇|过滤机|滤盘|圆盘", "转|卸|刮|洗|吹|吸|跟|时序"),
    "plant_belt": ("输送|皮带|胶带|带子", "仓|时间|速度|几秒|多久|交接|到达|终点|等候"),
    "plant_sampling": ("转|叶轮|轮子|叶片", "帧率|倒着|反着|采样|频闪|取一张|倒转"),
    "plant_clearance": (
        "碰|撞|干涉|穿到|穿过|穿模|挨上|净距|间隙",
        "运动|活动|两个|之间|连续|相邻|动态|插值",
    ),
    "plant_views": (
        "两台相机|两个视角|内外|双机位|两个镜头",
        "同一|同步|对上|一致|相位|角度",
    ),
    "plant_coverage": (
        "窗口|旁白|解说|镜头|那句话|几帧",
        "看得见|看不见|能看到|出镜|可见|挡|露出|覆盖",
    ),
    "plant_reuse": (
        "模型库|素材库|三维资产库|3d资产库|tripo|建模任务|建模单|建模订单",
        "已有|重复|查重|重试|找回|复用|续查|进度|续接|重提|重下|再次提交",
    ),
    "plant_review": ("生产|制造|加工|送审", "还缺|公差|图纸|资料|条件|齐全|复核|交给"),
    "power_origins": (
        "园区|电量|电价|抄表|购电|电力",
        "假设|真伪|实测|谁的|真实|来源|混用",
    ),
    "power_balance": (
        "电量|长协|光伏|度电|用电|负荷|自发|购电|买电|锁定电量",
        "多少电|需求|扣|减|净|平衡|得买|余量|还需|敞口",
    ),
    "power_stress": (
        "现货|兆瓦时|电价|价差|锁价|涨价",
        "多花|压力|预算|风险|假如|上涨|下跌|波动",
    ),
    "power_story": (
        "订单|购电|下单|模拟单|交易|成交",
        "新手|没买|第一次|实际买|还差|一部分|讲解|入门",
    ),
    "power_fanout": (
        "改成|改了|改动|变动|修改|换了|改价",
        "受到|联动|影响|牵连|哪些|同步改|跟着|重算|波及",
    ),
    "power_retime": (
        "字幕|字越|字都|字.*出来|时间码",
        "拼|章|分段|合并|提前|越早|错位|段长",
    ),
    "power_sync": (
        "音频|音轨|原声|音画|音包|声音|录音",
        "尾|结束|片长|停在哪|解码|补样|拼接|晚|早|同步|多了",
    ),
    "power_patch": (
        "局改|锁区|锁定|局部|只改",
        "替换|帧段|帧区间|保护|剪辑|动哪|改哪|片段",
    ),
    "power_compare": (
        "原片|原画|修改|局改|替换|重算|重做",
        "帧哈希|逐帧|残差|未改|三套|无损|其余|别的帧|其他帧|别处|外面有没有|从头重做",
    ),
    "power_handoff": ("课程|电力|课件|购电课", "移交|交接|交付|带走|离线|播放器"),
    "bank_anchor": (
        "手册|制度|识别稿|原文|条款|条文|条件|识别器|页码",
        "框|哪行|一行|行号|页|重复|定位|锚|出现两次",
    ),
    "bank_rules": (
        "坐席|座席|柜面|柜员|岗位|角色|客服|权限",
        "批准|有效|审批|可用|允许|能否|过期|生效|有权",
    ),
    "bank_replay": (
        "工单|回执|事件|客服|客户|接线员",
        "才看到|当时|昨天|跨日|回放|时间线|何时知道|当日|可见",
    ),
    "bank_day": ("日切|换日|补班|工作日|节假|午夜", "哪天|哪一|算|日期|账|次日|当天"),
    "bank_resolve": (
        "分期|持卡人|账单",
        "同一|两份|多笔|多张|哪笔|哪一|咨询|区分|歧义|指的",
    ),
    "bank_retries": (
        "受理|提交|点击|点了|重试|活动",
        "同时|先后|两次|重复|多次|两遍|双击|连按|连点|并发",
    ),
    "bank_late": (
        "提示|推荐|请求|弹窗|异步|弹出",
        "过期|迟到|旧|上一|切换|换了|晚到|滞后",
    ),
    "bank_quiz": (
        "练习|题目|试卷|测验|讲师|同题",
        "分别|题和选项|分发|拆|分开|教师|学员版|老师|讲师版",
    ),
    "bank_leaks": ("练习|试卷|学员|学生|考生", "藏|泄|泄漏|答案|解法|文件名|漏出|透题"),
    "bank_reopen": (
        "师生|讲师|教材|题号|题包|解析|练习",
        "复开|打开|交回|对不上|接收|还原|重开|可用性",
    ),
    "film_sources": (
        "跑分|指标|大模型|数字",
        "厂家|实测|厂商|出处|溯源|证据|来源|原始数据|回查",
    ),
    "film_shortlist": (
        "卖点|受众|开发者|观众|能力|亮点",
        "选出|选几|筛|前三|挑|最值得|留下|主打",
    ),
    "film_checkpoints": ("训练|微调|损失|loss", "曲线|折线|变化|下降|轮次|趋势|检查点"),
    "film_scores": (
        "评测|答题|样本|答对|分数",
        "矩阵|分母|判对|比例|正确率|准确率|判分|算分|通过率",
    ),
    "film_throughput": (
        "推理|模型|token|生成|吞吐",
        "每秒|耗时|等待|时延|首字|首词|多久|延迟|速率",
    ),
    "film_compare": (
        "模型|偏好票|答案|样本|匿名",
        "盲|评委|偏好|投票|配对|胜率|对打|平局",
    ),
    "film_trace": ("工具|智能体|agent|函数", "调用|失败|顺序|轨迹|重试|授权|先后"),
    "film_citations": (
        "知识库|rag|检索|引用|文献|检索|rag",
        "支持|出处|撑|漏|结论|依据|文章|原文|命中",
    ),
    "film_boundary": (
        "断网|本机|离线|本地|端侧|隐私",
        "机房|云|传输|边界|流向|出网|联网|离开",
    ),
    "film_storyboard": (
        "品牌|发布|产品|宣传|视频",
        "多少帧|分镜|结构|叙事|章节|节奏|脚本",
    ),
    "film_shots": (
        "几个镜头|跨镜|转场|前后镜头|上一镜|下一镜",
        "一致|对象|状态|连续|位置|衔接|变色|变样",
    ),
    "film_typography": (
        "数据卡|卡片|数字卡|跑分|指标|字体|排版",
        "横屏|横版|竖屏|竖版|遮挡|手机|字号|svg",
    ),
    "film_dubbing": ("术语|缩写|配音|旁白|中英", "念|发音|字幕|读|送读|校音"),
    "film_anchor": ("语音|念到|旁白|词首", "对齐|帧|同步|出现|亮起|动作|亮完"),
    "film_budget": (
        "显存|硬盘|磁盘|渲染|预跑|预热|试渲|开渲",
        "预算|预估|估算|余量|时间|分批|分几批|空间|成本|多久",
    ),
    "film_invariants": ("精修|二次渲染|seedance", "一致|技术|前后|变形|改掉|保留"),
    "film_redo": ("重渲|重做|重建|改稿|联动", "缓存|轨道|锁|增量|范围|字幕|旁白"),
    "film_seek": ("定位|拖动|回看|跳转|寻帧", "画面|空帧|重复|静帧|同一|一致"),
    "film_delivery": ("视频|成片|母版|交片", "规格|探针|质检|分辨率|帧率|码率|音轨"),
    "film_handoff": (
        "源代码|源码|发布片|视频|封面",
        "交接|清单|漏|齐全|打包|交付|移交",
    ),
}
PATTERNS = {
    key: tuple(re.compile(pattern) for pattern in value)
    for key, value in GROUPS.items()
}


# "模型" and "方向" also describe diagrams, inference and creative choices.
# Require an actual surface cue for these ambiguous subjects, and an edit,
# technical object and comparison cue when reviewing a diagram.
_NORMAL = re.compile("法线|(?<!方)法向|绕序|面朝[里内外]|面向内")
_NON_FACE = re.compile("坐标轴|坐标系|箭头|连线|图表|图例|流程图")
_ALTERNATE = {
    "bank_rules": (
        re.compile("规定|指引|通知|细则|规章|制度|条款"),
        re.compile("优先顺序|起止日|适用|用哪|遵循|执行哪"),
    ),
    "bank_reopen": (
        re.compile("讲师|教员|学员|师生|试卷|练习卷"),
        re.compile("接收方|收件人|传回|交付单|解包|错位|复开|重开"),
    ),
    "bank_leaks": (
        re.compile("题包|题库|练习|学员|试卷|试题|答题|考生"),
        re.compile("夹带|暴露|残留|泄漏|泄题|隐藏列|暗藏|藏有|泄露"),
    ),
    "bank_quiz": (
        re.compile("讲师|教员|授课人|教师"),
        re.compile("学员|学生|考生"),
        re.compile("两份|两套|分卷|分成|分开|拆分|一份|只留题|答题页"),
    ),
    "film_delivery": (
        re.compile(r"(?<![a-z0-9])(?:mp4|mov|mkv)(?![a-z0-9])|媒体探测"),
        re.compile("规格|分辨率|验收|封装|码率"),
    ),
    "film_compare": (
        re.compile("两组|两套|配对|模型|匿名"),
        re.compile("评委|盲评|投票|偏好票"),
    ),
    "plant_winding": (re.compile("模型|实体|三角形|闭合|多面体"), _NORMAL),
    "film_invariants": (
        re.compile("精修|重渲染|二次渲染|美化|润色"),
        re.compile("箭头|连线|端点|连接关系|数据流向|权限字段"),
        re.compile("对比|比对|对照|复核|验收|检查|核对|确认|是否|有没有|改变|前后"),
    ),
}
# Exclusions stay broader than positive recommendations. Do not turn
# previous "do not change model direction" exclusions into manual permission.
_WINDING_EXCLUSION = (
    re.compile("三角|网格|模型|闭合|多边形"),
    re.compile("内外|朝向|翻转|反了|方向|法向|绕序"),
)


def _signals(patterns, s):
    hits = []
    for pattern in patterns:
        match = pattern.search(s)
        if not match or match.group() in hits:
            return []
        hits.append(match.group())
    return hits


# "流向" can mean a process diagram, physical flow or even audience movement.
# Require concrete evidence of a deployment zone or a data crossing. Keep the
# original, broader vocabulary for exclusions, including old saved tasks.
_ZONE = re.compile(
    "内网|局域网|端侧|断网|设备内|端云|"
    "(?:本地|离线)(?:部署|推理|运行|模式|服务|处理|模型|存储)"
)
_DEVICE = re.compile("终端|手机|电脑|本机")
_NETWORK = re.compile("联网|出网|跨域|出域|数据边界")
_CLOUD = re.compile("公网|外网|公有云|私有云|云端|云上|云侧|云服务|上云|外部推理服务")
_DATA = re.compile("隐私|个人信息|敏感|数据|语音|音频|录音|对话|文本|向量|素材|原文")
_CROSSING = re.compile(
    "出网|出域|出境|跨域|外传|外部接口|上云|"
    "(?:传出|离开|越过|传到).{0,6}(?:网络|机房|内网|外网|公网|云端|设备|终端|局域网|外部)"
)
_LOCAL = re.compile("本地|离线")
_TRANSIT = re.compile(
    "传输|流向|流转|去向|越界|联网|出网|发送|传出|离开|跨域|出域|数据边界"
)


def _boundary_signals(s):
    for patterns in (
        (_ZONE, _CLOUD),
        (_ZONE, _TRANSIT),
        (_DEVICE, _CLOUD),
        (_DEVICE, _NETWORK),
        (_DEVICE, _DATA, _TRANSIT),
        (_DATA, _CROSSING),
        (_DATA, _CLOUD, _TRANSIT),
        (_LOCAL, _CLOUD),
    ):
        if hits := _signals(patterns, s):
            return hits
    return []


def may_recover(key, s):
    if key == "film_boundary":
        # Only the reviewed combinations or an explicit action can select it.
        return False
    if key != "plant_winding" or _NORMAL.search(s):
        return True
    return not _NON_FACE.search(s) and bool(PATTERNS[key][0].search(s))


def pair(key, s, *, exclusion=False):
    if key == "film_boundary":
        old = _signals(PATTERNS[key], s) if exclusion else []
        return old or _boundary_signals(s)
    if key == "plant_winding":
        if exclusion:
            denied = _signals(_WINDING_EXCLUSION, s)
            if denied:
                return denied
        elif not may_recover(key, s):
            return []
    return _signals(PATTERNS.get(key, ()), s) or _signals(_ALTERNATE.get(key, ()), s)


def build_terms(documents):
    """Compact reverse index of approved text only, no request or label history."""
    by_term = {}
    for key, source in documents.items():
        for match in re.finditer(r"[a-z0-9]{2,}|[一-龥]{2,}", source):
            word = match.group()
            terms = (
                [word]
                if word.isascii()
                else [word[i : i + 2] for i in range(len(word) - 1)]
            )
            for term in terms:
                by_term.setdefault(term, set()).add(key)
    # Generic words are weak evidence. Ignore terms shared by >15% of the catalog.
    return {
        term: (
            4
            if len(keys) == 1
            else 3
            if len(keys) <= 3
            else 2
            if len(keys) <= 6
            else 1,
            sorted(keys),
        )
        for term, keys in by_term.items()
        if len(keys) <= 9
    }


def term_evidence(text, terms):
    """Greedily retain distinct non-overlapping anchors, never boost repeated words."""
    seen = set()
    supported = {}
    for match in re.finditer(r"[a-z0-9]{2,}|[一-龥]{2,}", text):
        word = match.group()
        size = len(word) if word.isascii() else 2
        for i in range(len(word) - size + 1):
            term = word[i : i + size]
            if term in seen or term not in terms:
                continue
            seen.add(term)
            weight, keys = terms[term]
            for key in keys:
                supported.setdefault(key, []).append((-weight, match.start() + i, term))
    result = {}
    for key, matches in supported.items():
        selected = []
        occupied = set()
        strength = 0
        for inverse, offset, term in sorted(matches):
            span = range(offset, offset + len(term))
            if occupied.isdisjoint(span):
                occupied.update(span)
                selected.append(term)
                strength -= inverse
            if len(selected) == 4:
                break
        result[key] = (strength, selected)
    return result


# More specific operations can share the same nouns. Keep these paired
# anchors independent of catalog fragments, aliases and embedding scores.
# Each side must contribute its own span of evidence in the original task.
_FOCUS = {
    "plant_evidence": (
        "实拍|铭牌|实物图|同型|厂商|实物",
        "证实|推断|推测|猜|认定|依据|内部|实装|构造|佐证",
    ),
    "plant_photos": (
        "照片|图片|相册|相片|图像|图档|素材图",
        "编号|同名|撞名|文件名|重号|重名|同号|重复|去重",
    ),
    "plant_scale": (
        "三轴|尺量|实测值|长宽高|缩放|每轴|比例|量测|拉伸",
        "blender|模型|英寸|毫米|厘米|图纸|导入|导出",
    ),
    "plant_archive": (
        "blend|三维工程|场景文件|源工程|模型工程",
        "依赖|丢失|缺件|换机|漏带|外部引用|贴图|资源完整",
    ),
    "plant_slurry": (
        "矿浆|尾矿|精矿|品位|浓缩|选矿|底流|返砂|给矿|给料|浮选",
        "干固|固相|干矿|干重|干基|固体|固含|含固|浓度|含水|吨数|水量|固液|守恒|衡算",
    ),
    "plant_circuit": (
        "筛分|磨矿|破碎|旋流|返砂|分级|工艺|回路|磨机",
        "返料|回流|返回|闭环|闭路|回路|循环|回到",
    ),
    "plant_section": (
        "剖开|剖面|剖切|横切|切片|切平面|切开|截面",
        "孔洞|交线|轮廓|截线|多环|环数|周长|截取|闭合|相交|形状",
    ),
    "plant_trace": (
        "颗粒|矿粒|矿石|料粒|粒子|示踪点|标记点|小球|光点",
        "关键帧|管道|管路|轨迹|路径|流速|示踪|沿途|经过",
    ),
    "plant_screen": (
        "筛网|筛子|筛面|筛分|筛孔|振动筛",
        "大料|小料|粗细|细料|粗料|粒径|粒级|超粒|筛上|筛下|分流|孔径",
    ),
    "plant_drive": (
        "齿数|电机|滚筒|主轴|带轮|链轮|齿轮|减速|变速",
        "旋向|速比|转速|转向|方向|圈数|转几|转多|转动|正反|转每分",
    ),
    "plant_sampling": (
        "转子|叶片|叶轮|转轮|扇叶|旋转|转盘|转轴",
        "频闪|倒转|反转|帧率|采样|停转|混叠|反着|倒着|静止",
    ),
    "plant_clearance": (
        "活动件|运动|转动|旋转|部件|轨迹|零件|移动|行程",
        "碰撞|穿模|干涉|间隙|净距|擦碰|撞上|最近距离|相撞|最小距离|相交",
    ),
    "plant_views": (
        "双视|双画面|双机|两机|内外|两台相机|两个机位|切镜|两个镜头|两个角度",
        "部件号|零件号|同一|相位|转角|同步|时间差|对齐|对上",
    ),
    "plant_coverage": (
        "提到|说到|讲述|讲到|旁白|解说|叙述|讲解",
        "看到|可见|看见|看不到|遮挡|挡住|遮住|露出|出镜|拍到|看清",
    ),
    "plant_review": (
        "制造|投产|加工|投料|送审|放行|车间|公差",
        "送审|签审|工程师|量具|不确定度|误差|尺寸|资料|复测|计量|检测|图纸",
    ),
    "power_origins": (
        "抄表|电价|电量|购电|电费|电厂|发电|园区|千瓦时|负荷|成交价|均价|兆瓦时|电力",
        "归属|口径|出处|来源|证明|实测|单据|假定|算例|虚构|真实|实际发生|混用|模拟值",
    ),
    "power_balance": (
        "万度|用电|自用|购电|锁量|自发|电量|光伏|长协|负荷|电力",
        "净需求|扣除|余量|还差|外购|还要买|缺口|敞口|补买|抵扣|尚需",
    ),
    "power_stress": (
        "现货|电价|涨幅|价差|涨价|每兆瓦时",
        "额度|上限|风险|应急|损失|敞口|预算|扛住|承受|多花",
    ),
    "power_fanout": (
        "调价|改价|电价|负荷|单元格|改数|改动|数值|电量|报价",
        "引用链|哪几页|题库|习题|重录|联动|影响|传播|连带",
    ),
    "power_sync": (
        "音频包|音轨|音画|音包|声音包|有效样本",
        "对齐|补齐|拼接|尾部|片尾|采样|补样|断点|错位|码时|同步|对不上|解码",
    ),
    "power_patch": (
        "剪口|入点|出点|插片|锁区|锁定|审批区|修补|补丁|局改|改动范围|允许修改",
        "帧段|帧号|片段|区间|边界|范围|越界|锁住|音轨|样点|剪辑",
    ),
    "power_compare": (
        "原版|重算|原片|旧版|母版|补丁版|修改版|局部更新|局部替换|整片重渲",
        "逐帧|越过|未改|校验值|差异帧|无损|帧差|其他帧|帧摘要|帧哈希",
    ),
    "bank_anchor": (
        "条款|条文|规定|引用|原文|制度|手册|扫描|ocr|原件|页码|文字框",
        "框号|定位|页码|哪页|哪一页|哪行|哪一行|行号|重复|坐标|锚点|几次",
    ),
    "bank_rules": (
        "通知|指引|权限|岗位|制度|操作规程|业务规则|细则|条款|规定|规章",
        "生效|实施日|适用|执行哪|用哪|依据|失效|有效|审批|办理|能否|权限",
    ),
    "bank_replay": (
        "工单|事件|业务端|受理|回执|业务状态|客服|客户|岗位|申请单",
        "可知|可见|放一遍|当时看到|重放|回放|那一刻|状态变化|先后顺序|提前透露|时间线",
    ),
    "bank_day": (
        "时区|营业日|工作日|自然日|假期|午夜|节假|凌晨|跨年|次日|业务日",
        "记账日|账务日|业务日|哪天|哪日|日期|顺延|跨日|归属",
    ),
    "bank_resolve": (
        "分期|账单|还款|结清",
        "当期|当月|哪笔|多笔|那一笔|这笔|歧义|多张|两笔|两张|哪条|哪一|指代|指的是|意图",
    ),
    "bank_retries": (
        "提交|受理|点击|报名|登记|申请|重试|请求号|兑换",
        "幂等|重试|第二次|连点|双击|两遍|第二条|重复|两个会话|并发|同时|再点|多次",
    ),
    "bank_late": (
        "气泡|提示|弹窗|回包|异步|回执|推荐|建议",
        "过时|过期|作废|迟到|晚来|晚到|旧的|上一次|已经切换|切换后|变更后|改问|换话题|还在推荐",
    ),
    "bank_quiz": (
        "讲师|教师|教员|老师|授课|培训师",
        "学员|学生|考生|受训|答题者|答题人|考员|听课",
    ),
    "bank_leaks": (
        "题包|试卷|试题|学员|练习|答题|考生|题目|学生",
        "泄露|暗藏|夹带|藏有|暴露|残留|泄漏|泄题|文件名|隐藏|漏出|剧透",
    ),
    "bank_reopen": (
        "题包|讲师|学员|教员|答案|讲解|师生|习题|教材|试卷|题号",
        "重开|清点|传回|交回|交付单|复开|接收方|接收后|收件|解包|重读|错位|对应错|复原|重新打开",
    ),
    "film_sources": (
        "指标|数字|数据卡|跑分|性能数据|测试结果|成绩",
        "原始报告|实测|证据|出处|宣称|披露|来源|可追溯|溯源|实验结果|原始数据",
    ),
    "film_scores": (
        "答对|打分|判卷|评测|逐题|评分|样本|判题",
        "格子|矩阵|对错|漏评|算分|正确率|通过率|准确率|给分|分母|色块|重复打分",
    ),
    "film_compare": (
        "模型|匿名|两套|两组|回答|推理结果|答卷",
        "公平|配对|评委|胜率|平局|投票|盲评|偏好|打平",
    ),
    "film_trace": (
        "助手|智能体|agent|工具|函数",
        "调用|报错|失败|重试|时序|先后|执行顺序|轨迹|权限",
    ),
    "film_citations": (
        "知识库|检索|rag|引用|引文|文献",
        "找回|支持|支撑|命中|依据|原句|证据|出处|结论|回答|原文",
    ),
    "film_storyboard": (
        "宣传片|产品片|镜头|分镜|片头|开场|收尾",
        "分配|权重|总时长|节奏|时长分|分镜|占比|叙事|编排",
    ),
    "film_shots": (
        "前后镜头|下一镜|下一个镜头|转场|跨镜|跨场景|相邻镜头|切镜",
        "变色|对象|颜色|状态|箭头|连贯|一致|连续|位置|节点",
    ),
    "film_typography": (
        "数字|字体|图卡|卡片|标题|数据卡|数字卡|排版|文字",
        "横屏|竖屏|竖版|横版|小屏|手机屏|安全区|字号|遮挡|适配",
    ),
    "film_dubbing": (
        "缩写|讲稿|旁白|台本|术语|配音|专有名词",
        "读法|读音|发音|校音|怎么读|怎么念|念法",
    ),
    "film_anchor": (
        "词首|念到|说到|说出|读到|语音|旁白",
        "亮起|高亮|几帧|哪帧|亮了|动作|出现|对齐",
    ),
    "film_budget": (
        "试跑|试渲|预跑|预热|渲染|外置盘",
        "显存|耗时|渲完|预估|估算|余量|硬盘|空间|分批",
    ),
    "film_redo": (
        "素材|镜头|合成|音轨|图标|旁白|图层",
        "局部重渲|重新渲|重新出图|失效|依赖|锁住|重做|返工|重建|重算|增量",
    ),
    "film_seek": (
        "回看|跳回|跳到|播放头|拖动|跳转|定位",
        "空白|卡帧|静止|重复|静帧|同帧|冻结|重现|同一帧|一致",
    ),
    "film_delivery": (
        "mp4|mov|成片|成品片|交片|交付视频|交付片",
        "分辨率|规格|验收|码率|音轨|封装|画幅|宽高|声道|编码",
    ),
    "film_handoff": (
        "短片|工程|宣传片|发布片|源码|源文件|素材包",
        "重开|复开|交接|接手|清点|移交|打包|接收|漏项",
    ),
}
_FOCUS = {key: tuple(re.compile(p) for p in parts) for key, parts in _FOCUS.items()}


def focus(key, s):
    """Two distinct literal spans; a repeated noun is never its own predicate."""
    patterns = _FOCUS.get(key)
    if not patterns:
        return []
    if key == "bank_quiz" and not re.search(
        "题|练习|试卷|测验|分包|答案|试题|案例|考卷", s
    ):
        return []
    first, second = patterns
    left = first.search(s)
    if not left:
        return []
    for right in second.finditer(s):
        if right.group() != left.group() and (
            right.end() <= left.start() or right.start() >= left.end()
        ):
            return [left.group(), right.group()]
    return []
