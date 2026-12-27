from ..production import *
import unicodedata

SPEC = spec(
    "中英任务导航",
    "输入任务或中英文关键词，人工确认后跳转。多种意图、否定词与类型不匹配只提示，不自动执行。",
    text("prompt", "我想…", "查看收件指纹"),
)
TERMS = {
    "v100": "委托书|委托|brief",
    "v101": "收件指纹|素材收件|素材指纹|intake|inspect file",
    "v102": "撤权|授权到期|revoke rights",
    "v104": "pdf|讲义页|原文定位",
    "v105": "证据争议|conflict",
    "v106": "换热|热容|heat exchange",
    "v107": "量纲|dimension graph",
    "v109": "跨日|回执|replay events",
    "v111": "教学脚本|lesson plan",
    "v114": "配色|品牌母版|palette",
    "v115": "字幕版式|caption layout",
    "v116": "双人复核|two person",
    "v117": "按接收人|delivery package",
    "v119": "工作断点|bookmark",
    "v200": "工程图纸|图纸接收|drawing intake",
    "v201": "矢量尺寸|vector dimension",
    "v204": "台阶轴|多阶轴|shaft",
    "v205": "盲孔座板|blind hole",
    "v206": "垫片|gasket",
    "v209": "装配树|装配清单|bom",
    "v210": "干涉|interference",
    "v212": "爆炸图|爆炸与复位|explode",
    "v214": "仪表盘|表盘|dial",
    "v217": "像素脱敏|打码|redact",
    "v300": "运镜|环绕轨道|camera path|orbit",
    "v301": "blender|摄影机工程",
    "v302": "动态棚拍|render shot",
    "v310": "虚幻|unreal|ue camera",
    "v313": "接触印样|contact sheet",
    "v318": "词帧|cue layer",
    "v400": "教学剪辑|lesson outline",
    "v401": "整课母片|timed master",
    "v402": "分句清单|cue sheet",
    "v403": "接收录音|recording intake",
    "v404": "原声替换|采用补录|replace narration",
    "v408": "转场|transition",
    "v412": "增量对照|复演|cache comparison",
    "v416": "插播|insert player",
    "v418": "归档课|课程归档|course archive",
    "v500": "成员分工|roles",
    "v501": "租约|lease",
    "v502": "预算|budget",
    "v506": "账单|billing",
    "v507": "扩展注册|register plugin",
    "v509": "个人模型|接入盘点|provider",
}


# Synonyms remain available to the operator in phrases.json.
ALIASES = {
    "v106": "热交换|出口温度|counterflow|heat exchanger",
    "v107": "单位校验|dimensional analysis|dimension check",
    "v109": "事件回放|状态重放|event replay|receipt",
    "v114": "品牌色|色板|brand template|brand color|brand colour",
    "v115": "字幕检查|字幕安全区|字幕排版|check subtitle|subtitle safe|caption safe|subtitle layout",
    "v200": "机械图|机加工图|工程图|接收图纸|登记图纸|导入图纸|shop drawing|technical drawing|engineering drawing|import drawing|log drawing",
    "v201": "标注尺寸|尺寸标注|提取尺寸|读取尺寸|抽取尺寸|尺寸提取|vector annotation|extract dimension|read dimension|dimension callout",
    "v204": "阶梯轴|分段轴|阶轴|转轴|车轴",
    "v205": "盲孔|不贯穿|底座板|base plate|mounting plate",
    "v206": "密封垫|法兰垫|垫圈|washer|seal ring",
    "v209": "物料清单|零件清单|装配关系|装配层级|assembly tree|parts list|bill of materials|assembly hierarchy",
    "v210": "碰撞|相交|穿模|穿入|相互重叠|clash|collision|intersect|intersection|overlap",
    "v212": "爆炸视图|爆炸分解|拆解图|爆炸示意|exploded view|exploded diagram|exploded assembly|reassembly",
    "v214": "压力表|指针表|刻度盘|仪表指针|gauge|pressure meter",
    "v217": "遮住|遮盖|去标识|马赛克|模糊处理|遮挡铭牌|redaction|obscure|blur|mask out|anonymize",
    "v300": "环绕|环拍|绕拍|推镜|摄像机轨迹|相机轨道|摄影机路径|机位轨迹|camera move|camera rail|camera trajectory|tracking shot|dolly|circle around|fly around",
    "v301": "相机工程|原生工程|blend file|editable camera",
    "v302": "棚拍视频|视频棚拍|棚拍短片|渲染短片|动画渲染|渲染动画|studio shot|studio video|turntable|render animation|render a clip",
    "v310": "ue|ue5|虚幻引擎|unreal engine",
    "v313": "接触表|印样|接触片|帧拼图|审片拼图|缩略图表|frame grid|thumbnail sheet|thumbnail grid|proof sheet|frame sheet",
    "v318": "词对帧|对齐词|帧对齐|帧同步|术语对齐|字词对齐|术语锚点|word cue|frame cue|word to frame|word alignment|keyword timing",
    "v400": "教学提纲|课程大纲|课程提纲|课程结构|教学大纲|课程编排|course outline|teaching outline|class outline|lesson structure",
    "v401": "定时母版|整课成片|定长母片|整课母版|整课渲染|整课导出|course master|lesson master|full lesson|timed export",
    "v402": "分句|录音单|录音任务|录音清单|送读清单|逐句清单|recording cue|recording list|voiceover cue|recording sheet|recording script",
    "v403": "导入录音|导入配音|接收配音|收录音|录音入库|录音接收|import recording|ingest recording|ingest audio|recording import|import audio",
    "v404": "替换原声|换旁白|替换录音|替换旁白|旁白替换|替换配音|换掉原声|补录替换|replace voice|replace recording|replace audio|voice replacement|punch in",
    "v408": "叠化|淡入淡出|交叉淡化|溶解|crossfade|cross fade|dissolve|fade between",
    "v412": "冷暖对照|冷暖构建|增量输出|增量渲染|缓存比对|缓存命中|incremental|cold render|cache hit",
    "v416": "离线播放器|断点续播|offline player|offline playback|interlude|insertion player",
    "v418": "课程打包|打包课程|封装课程|归档课程|课件归档|course package|course bundle|lesson archive|package course",
    "v500": "人员分工|分配角色|成员权限|项目分工|角色分配|分配权限|项目成员|role|assign member|team permission",
    "v501": "工单锁|锁定工单|认领任务|认领工单|claim task|claim ticket|lock task|work order lock",
    "v502": "预占|预留费用|留款|估算费用|reserve funds|spending limit|cost reservation",
    "v506": "对账|核账|帐单|账目比对|invoice|reconcile|reconciliation",
    "v507": "插件注册|注册插件|注册扩展|扩展登记|插件登记|register extension|plugin registration|extension registration",
    "v509": "供应商配置|模型盘点|可用模型|模型配置|模型接入|模型清单|模型列表|model inventory|available model|model access|configured model|model configuration",
}
for key, terms in ALIASES.items():
    TERMS[key] += "|" + terms


def route(s, kind):
    s = unicodedata.normalize("NFKC", expect(s, 250)).lower().replace("’", "'")
    s = re.sub(r"[\s_-]+", " ", s).strip()
    if re.search(
        r"(?<!识)(?<!分)别(?!名|人)|停止|暂停|撤销|不要|取消|不想|不用|不许|禁止|算了|不必|停下|停一|先停|先缓|作罢|不再|暂不|不做|改主意|\b(no|stop|pause|quit|abort|cancel|halt|not|never|don'?t|without|skip|hold off|hold on|forget it|discard|leave .{0,60}alone)\b",
        s,
    ):
        return [], "已取消"
    if re.search(
        r"采购|购买|买入|买一|下单|支付|付款|寄到|打印|发短信|邮件发送|发邮件|开动|关机|上传到|发布到|公开发布|预订|预约|\b(pay|purchase|buy|order online|email|mail|book|print|ship to|publish|shut down|upload to)\b",
        s,
    ):
        return [], "本机未提供这项操作"

    def matches(w):
        return (
            re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?:s|es)?(?![a-z0-9])", s)
            if w.isascii()
            else w in s
        )

    keys = [k for k, v in TERMS.items() if any(matches(w) for w in v.split("|"))]
    patterns = {
        "v107": r"dimension.{0,25}(formula|equation|unit)",
        "v115": r"查.{0,3}字幕|字幕.{0,4}(查|边界|安全)",
        "v200": r"(导入|接收|登记|接管).{0,9}图纸|(intake|log|import|receive).{0,15}drawing",
        "v201": r"(提取|识别|标注|读取|抽取).{0,9}尺寸",
        "v217": r"(盖住|隐去|隐藏|遮掉|遮蔽).{0,20}(号码|铭牌|编号|人脸|车牌)",
        "v300": r"围绕|绕.{0,12}(一圈|旋转|转一|拍摄|转动)|circle .{1,32}(track|camera|focus)",
        "v313": r"(帧|缩略图).{0,12}(一张|平铺|网格|拼到|拼成)",
        "v318": r"(词|术语).{0,14}帧|(term|word|keyword).{0,28}frame|frame.{0,22}(term|word)",
        "v401": r"(整课|全课|完整课程).{0,9}(母片|母版|成片|定长|导出)",
        "v402": r"(split|break).{0,18}(narration|voiceover|sentence)|按句.{0,8}(旁白|录音)",
        "v403": r"(导入|接收|上传|导进).{0,12}(配音|录音|音轨)|(ingest|import|load).{0,27}(recording|voiceover|voice over|wav|narration)",
        "v404": r"(换掉|替换|更换|换成|换上).{0,14}(音频|录音|原声|配音|旁白|句)|replace.{1,30}(line|narration|voice|recording|take)",
        "v418": r"(打包|归档|封装).{0,10}课|(archive|package|bundle).{0,22}(course|lesson)",
        "v500": r"(指派|分配|设置).{0,8}(人员|成员|分工|权限|角色)",
        "v501": r"(认领|独占|锁住|上锁).{0,10}(任务|工单)|(?:claim|lock).{0,18}(task|ticket|job|work order)",
        "v507": r"(注册|登记).{0,12}(扩展|插件)|register.{0,24}(extension|plugin)",
        "v509": r"(检查|盘点|查看|列出).{0,9}(模型|供应商|服务商).{0,8}(接入|配置|可用|清单)|(?:list|check).{0,22}(local model|api key|model provider)",
    }
    # Action/object pairs need a verb and domain evidence. A noun alone
    # cannot authorize anything, even with a single candidate.
    paired = {
        "v204": r"轴.{0,12}(?:多|几|[二三四五六七八九\d])段.{0,8}(?:直径|外径)",
        "v205": r"(?:座|板).{0,16}(?:不打穿|不穿透|未贯穿).{0,3}孔",
        "v210": r"穿到.{0,8}(?:里面|内部)|(?:壳|盖|零件|螺钉).{0,14}(?:会不会撞|撞在一起|相碰)",
        "v212": r"拆开.{0,5}(?:看|展示|示意)",
        "v217": r"(?:hide|remove|blur|redact).{0,10}(?:nameplate|metadata|serial)",
        "v300": r"镜头.{0,5}绕着|绕着.{0,10}对准",
        "v302": r"棚拍.{0,4}(?:视频|短片)|白棚.{0,14}(?:展示|短片)|studio (?:product|turntable)|product .{0,40}studio",
        "v313": r"(?:取景|关键帧).{0,12}(?:排一版|小样|并排)",
        "v400": r"课.{0,3}提纲|outline .{0,8}(?:class|lesson)",
        "v401": r"课.{0,8}(?:卡在|控制在).{0,10}(?:分钟|秒)|(?:fit|time).{0,12}lesson.{0,24}seconds",
        "v402": r"每一句.{0,16}(?:录|出张表)|sentence by sentence.{0,12}recording",
        "v403": r"(?:录音|音频).{0,24}收进|(?:ingest|import).{0,14}(?:audio|takes)",
        "v404": r"旁白.{0,6}换成|(?:swap|replace).{0,16}narration",
        "v412": r"只重新生成.{0,10}(?:改过|变化|部分)",
        "v416": r"跳过.{0,6}(?:回顾|片段)|skippable (?:clip|recap)|local player.{0,20}(?:clip|class)",
        "v418": r"课.{0,18}(?:归档|打包)|archive.{0,32}course",
        "v500": r"权限.{0,8}只读|read only access",
        "v501": r"锁.{0,8}工单|工单.{0,15}锁起|lock.{0,32}work order",
        "v507": r"register.{0,28}plug in",
        "v509": r"盘点.{0,16}(?:模型供应商|模型服务商)",
    }
    for k, rule in paired.items():
        if k not in keys and re.search(rule, s):
            keys.append(k)
    for k, rule in patterns.items():
        if k not in keys and re.search(rule, s):
            keys.append(k)
    from .n002 import split

    if re.search(
        r"作废|中止|别动|算啦|先停|不继续|停住|打住|暂缓|先不|算了|停了|不用|先等等|取消|先放下|撤掉|先等一下|\b(wait|freeze|hold it|hold that|pause|halt|forget|drop it|scratch that|abandon|stand down|dismiss|interrupt|nevermind|never mind|back out)\b",
        s,
    ):
        return [], "已取消"
    if re.search(
        r"快递|邮寄|寄出|寄往|寄给|发给|转账|下单|发货|拼车|订票|购买|外卖|关闭电脑|上传至|下发到|发送到|上架|订购|发微信|查天气|\b(?:send|buy|book|post to|order a|transfer money|publish|wire|ship the|print|upload)\b",
        s,
    ):
        return [], "本机未提供这项操作"
    more = {
        "v100": r"简报|任务书|立项|project brief",
        "v101": r"文件指纹|文件摘要|素材验收|checksum|fingerprint",
        "v102": r"撤回.{0,9}(许可|授权)|撤销授权|revoke (?:an? )?(?:access|license|permission)",
        "v105": r"冲突|事实争议|证据矛盾|conflicting",
        "v106": r"热容流率|换热器|heat (?:balance|capacity)",
        "v107": r"单位一致|单位对不对|unit consistency|unit check",
        "v109": r"业务日|跨天|跨午夜|midnight|event log",
        "v111": r"教案|教学设计|授课脚本|讲课稿|lesson script",
        "v114": r"品牌配色|视觉母版|色卡|配色方案|brand kit|colour scheme",
        "v115": r"字幕.{0,10}(越界|放得下|遮挡|宽度|溢出|布局)|caption.{0,16}(overflow|width|margin)",
        "v116": r"二人复核|双签|双人.{0,7}(确认|审核|审签)|dual (review|approval)|second reviewer",
        "v117": r"接收人|收件人|交接包|recipient|handoff package",
        "v119": r"记住.{0,5}(进度|位置)|保存进度|工作书签|resume point|checkpoint",
        "v200": r"图号|零件图|图纸.{0,8}(收件|登记|入库|导入|接收|归档)|drawing (number|revision|register|intake)|register .{0,15}drawing",
        "v201": r"尺寸线|矢量.{0,12}(尺寸|标注)|图.{0,10}(标注|提取尺寸)|标出.{0,8}尺寸|尺寸.{0,5}(提取|列表)|\bdimensions?.{0,24}(pdf|drawing)|extract.{0,24}(annotation|dimension)|dimensions? from",
        "v204": r"轴肩|阶梯形轴|多段轴|轴段|阶梯.{0,6}轴|shaft|stepped axle",
        "v205": r"座板|安装底板|底板.{0,12}孔|blind (bore|drill)",
        "v206": r"垫片|密封圈|密封环|带耳垫|sealing ring",
        "v209": r"装配层次|装配结构|物料表|零部件清单|用料表|装配件列表|assembly (list|structure)|material list|part list",
        "v210": r"相撞|碰到|穿透|重叠|会不会撞|互相撞|装配冲突|interfer|collid|penetrat",
        "v212": r"爆炸|拆分.{0,5}(零件|部件)|分解图|拆散|explode|explosion view",
        "v214": r"指针|量程|刻度|manometer|instrument face",
        "v217": r"遮.{0,6}(号|标|牌|文字)|脱敏|隐去|抹掉|模糊|马赛克|去掉.{0,5}铭牌|pixelate|mask.{0,12}(label|plate|number)|black out",
        "v300": r"相机路径|绕.{0,12}(一周|圈)|摄影机轨迹|摄像机路径|镜头轨迹|跟拍|绕行|camera.{0,5}(curve|route|track|arc)|flyaround",
        "v301": r"\\.blend\b|布光工程|原生摄影机|editable .{0,8}scene",
        "v302": r"棚拍|转台视频|渲染.{0,6}(视频|片段)|studio render|render.{0,16}(shot|video|clip)",
        "v313": r"九宫格|联系表|帧拼|缩略图|关键帧.{0,8}(对照|拼)|thumbnails?|storyboard sheet|proof grid",
        "v318": r"词窗|逐词|术语.{0,8}高亮|高亮.{0,5}词|word.{0,8}(highlight|cue|timing)|cue.{0,5}word",
        "v400": r"教学大纲|授课提纲|课程提纲|分镜提纲|教学编排|教学结构|授课大纲|教学顺序|课程大纲|outline",
        "v401": r"定时成片|定长成片|全课母片|整课|全课|母片|master video|fixed duration|course.{0,16}seconds?",
        "v402": r"分句|录音表|录音稿|逐句.{0,6}(录音|清单)|配音清单|拆句|逐句拆|voice.over (list|sheet)|recording (task|cue|sheet)|sentence.{0,5}(list|split)",
        "v403": r"录音.{0,10}(导入|收件|入库|接收)|(?:接收|导入).{0,12}(音频|干声)|(?:voice|audio) intake|recording batch",
        "v404": r"补录|重配|换.{0,10}(句|旁白|原声)|替换.{0,10}(声音|解说)|replace.{0,16}(sentence|sound|dub)|swap.{0,12}(take|voice|audio)",
        "v408": r"淡出|淡入|渐变切换|交叉溶|溶叠|\bfade|fade out",
        "v412": r"增量|重算|复算对照|冷热|冷启动.{0,10}(对比|渲染)|重建对照|rebuild|incremental|cached render",
        "v416": r"附片|插入播放|离线播放|插片播放|interruption player|insert.{0,10}(player|clip)|cutaway",
        "v418": r"课程包|课程.{0,8}(导出|打包|归档)|封包课程|离线课件|archive.{0,12}(class|course)|teacher.{0,6}package",
        "v500": r"团队成员|项目角色|分工表|分配.{0,10}(角色|权限)|人员权限|team member|project access|grant.{0,16}access",
        "v501": r"工单.{0,5}(锁|认领|独占)|锁定任务|独占工单|claim.{0,16}(job|order|task)|ticket lock",
        "v502": r"预留.{0,12}(费用|资金|元)|reserve.{0,12}(cost|fund|money)|预算",
        "v506": r"对帐|账单|核销差额|核对.{0,8}(费用|账目)|vendor bill|statement",
        "v507": r"登记.{0,10}(插件|扩展)|注册.{0,10}渲染|加载插件|register.{0,12}(renderer|plug in)",
        "v509": r"(模型|供应商).{0,6}(盘点|配置|可用性)|可用.{0,10}模型|模型清单|model.{0,10}(inventory|availability|configuration)|provider list",
    }
    more["v310"] = r"虚幻|sequencer|\bue5?\b"
    keys = list(
        dict.fromkeys(
            keys + [k for k, pattern in more.items() if re.search(pattern, s)]
        )
    )
    if (
        "v310" in keys
        and "v300" in keys
        and not re.search(r"另外|以及|as well as|and then", s)
    ):
        keys.remove("v300")
    if (
        "v104" in keys
        and "pdf" in s
        and re.search(r"pdf\s*图|drawing|工程图", s)
        and re.search("尺寸|dimension", s)
        and not re.search("讲稿|讲义|lecture", s)
        and "v201" not in keys
    ):
        keys.append("v201")
    if "v104" in keys and any(x in keys for x in ("v200", "v201")):
        keys.remove("v104")
    if (
        "v201" in keys
        and "v200" in keys
        and not re.search("再|然后|还是|或者|并且| and | or ", s)
    ):
        keys.remove("v200")
    if "v210" in keys and "v105" in keys and "装配冲突" in s:
        keys.remove("v105")
    if (
        len(split(s)) > 1
        and len(keys) == 1
        and keys[0] in ("v310", "v210", "v212")
        and not re.search(r"以及|另外|as well as|and then", s)
    ):
        if kind == "cad":
            return keys, "待确认"
    if len(split(s)) > 1 and len(keys) < 2:
        return keys, "含多个动作，请逐项确认"
    if len(keys) != 1:
        return (
            keys,
            "找到多个意图，请一次只选一项" if keys else "未识别，请查看动作词典",
        )
    if keys[0][1] in "23" and kind != "cad" or keys[0][1] == "4" and kind != "film":
        return keys, "当前项目类型不匹配"
    return keys, "待确认"


def run(ctx, d):
    keys, reason = route(d["prompt"], ctx.project.kind)
    dump(ctx, "phrases.json", TERMS)
    r = result(
        reason,
        [{"目标": k, "说法": TERMS[k]} for k in keys or TERMS]
        if reason != "已取消"
        else [],
    )
    if reason == "待确认":
        r["route"] = keys[0]
    return r
