"""Independent regressions for the local cut ledger and read-only conformer."""

import csv
import io
import json
from copy import deepcopy
from fractions import Fraction

import pytest
from PIL import Image

from frametrace import cg_edit_next as e
from frametrace import cg_edit_next_delivery as d
from frametrace import cg_edit_next_mix as m
from frametrace.power_review.common import sha256, wave_data
from tools import cg_edit_next as cli


def clip(name, start, stop, src=12, track="V1", **kwargs):
    return {
        "id": name,
        "start": start,
        "stop": stop,
        "track": track,
        "asset": "mill",
        "src": src,
        "speed": 1,
    } | kwargs


def sequence(*clips):
    return {
        "fps": 24,
        "assets": {"mill": {"fps": 24, "frames": 240, "sha256": "a" * 64}},
        "clips": list(clips),
        "locks": [],
    }


def run(p, name, **kw):
    return e.edit(p, [dict(op=name, **kw)], e.signature(p))


def test_v851_ledger():
    """核查多轨身份、源帧边界和重叠|乱序片自动排序，拒绝源越界及同轨重叠|嵌套序列导入"""
    p = sequence(clip("b", 6, 10), clip("a", 0, 6), clip("voice", 1, 9, track="A1"))
    assert [x["id"] for x in e.ledger(p)["V1"]] == ["a", "b"]
    p["clips"][0]["start"] = 5
    with pytest.raises(ValueError, match="冲突"):
        e.ledger(p)
    with pytest.raises(ValueError, match="素材"):
        e.ledger(sequence(clip("x", 0, 10, 239)))


def test_v852_board():
    """按镜头权重分配整帧并保底|相同余数优先前镜，短于最低片长时拒绝|真人节奏判断"""
    assert e.board(26, [1, 1, 2], 3) == [7, 7, 12]
    assert e.board(5, [1, 1, 1]) == [2, 2, 1]
    with pytest.raises(ValueError):
        e.board(7, [2, 1, 1], 3)


def test_v853_index():
    """快照索引检索可见段与缺口|跨边界、首尾空隙及原稿变化后仍保留快照|监看解码耗时"""
    p = sequence(clip("x", 5, 10), clip("y", 14, 18))
    idx = e.Index(p)
    p["clips"].clear()
    assert [x["id"] for x in idx.span("V1", 10, 15)] == ["y"]
    assert idx.gaps("V1", 2, 20) == [[2, 5], [10, 14], [18, 20]]
    assert not idx.gaps("V1", 15, 17)


def test_v854_conform():
    """混合帧率与倒放精确取源|24 帧项目倒放 30 帧素材核对重复及跳帧|光流补间"""
    c = clip("m", 0, 6, 10, speed="-1/2")
    p = sequence(c)
    p["assets"]["mill"]["fps"] = 30
    assert list(e.conform(p, c)) == [10, 9, 8, 8, 7, 6]
    assert e.position(p, c, 5) == Fraction(55, 8)


def test_v855_vfr():
    """按时间戳表转换变帧率素材|非零起点长短帧按显示区间匹配，拒绝重复时间戳|含 B 帧封装实片"""
    assert e.vfr([200, 220, 290, 320], "1/1000", 25) == [0, 1, 1]
    with pytest.raises(ValueError):
        e.vfr([0, 2, 2, 3], "1/24", 24)


def test_v856_timecode():
    """29.97 与 59.94 丢帧时码|分钟跳号、十分钟不跳号及跨日保护|外部 LTC 对表"""
    assert e.tc(1800, "30000/1001") == "00:01:00;02"
    assert e.tc(17982, "30000/1001") == "00:10:00;00"
    assert e.tc(3600, "60000/1001") == "00:01:00;04"
    with pytest.raises(ValueError):
        e.tc(86400 * 24, 24)


def test_v857_handles():
    """正放、倒放、静帧计算镜头余量|倒放步进两帧与冻结无穷余量分开表达|实拍源前后废帧标注"""
    c = clip("m", 10, 15, 237, speed=-2)
    p = sequence(c)
    assert e.handles(p, c) == (1, 114)
    c["speed"] = 0
    assert e.handles(p, c) == (None, None)


def test_v858_snap():
    """吸附最近帧并按标记层级破同距|等距离取较高优先级，远处保持原位|实体控制器手感"""
    assert e.snap(100, 5, [[103], [97]]) == 103
    assert e.snap(100, 5, [[103], [99]]) == 99
    assert e.snap(100, 1, [[102]]) == 100


def test_v859_multicam():
    """机位时钟偏移与同事件切换|负偏移核对源帧并拒绝夹入其他事件|多机实拍时钟漂移"""
    angles = {
        "wide": {"event": "drop", "offset": 3, "frames": 50},
        "detail": {"event": "drop", "offset": -2, "frames": 21},
    }
    cuts = [("wide", 0, 10), ("detail", 10, 22)]
    assert [x["src"] for x in e.multicam(cuts, angles, "drop")] == [3, 8]
    angles["detail"]["event"] = "reset"
    with pytest.raises(ValueError):
        e.multicam(cuts, angles, "drop")


def test_v860_safe_title():
    """字幕避开设备标注及安全框|下方被占时移至上方，双侧冲突拒绝放置|逐帧分割与视觉复核"""
    assert e.overlay(100, 50, (40, 8), 5, [(10, 35, 40, 14)]) == [30, 5, 40, 8]
    with pytest.raises(ValueError):
        e.overlay(100, 50, (40, 8), 5, [(10, 1, 80, 48)])


def test_v861_split():
    """无损分切保留源子帧|半速奇数帧分切前后逐帧取源一致|跨工具分切往返"""
    c = clip("x", 0, 9, 2, speed="1/2")
    p = sequence(c)
    q = run(p, "split", id="x", at=5, right="r")
    assert q["clips"][1]["src"] == "9/2"
    assert m.diff(p, q) == {}
    assert [i for x in q["clips"] for i in e.conform(q, x)] == list(e.conform(p, c))


def test_v862_ripple():
    """联动轨波纹修剪与轨锁保护|同步推后旁白、字幕，锁住字幕时整体拒绝|跨切点词内重录"""
    p = sequence(
        clip("x", 0, 9, group="g"),
        clip("b", 9, 18),
        clip("a", 1, 4, track="A1", group="g"),
        clip("vo", 11, 15, track="A1"),
        clip("t", 1, 4, track="T1", group="g"),
        clip("st", 11, 15, track="T1"),
    )
    q = run(p, "ripple", id="x", delta=3)
    assert [x["start"] for x in q["clips"]] == [0, 12, 1, 14, 1, 14]
    p["locks"] = ["T1"]
    with pytest.raises(ValueError, match="锁定"):
        run(p, "ripple", id="x", delta=3)
    assert p["clips"][0]["stop"] == 9


def test_v863_roll():
    """滚动切点并守住总片长|改变切点时保留右镜同时间的原帧|对白预卷与尾音核听"""
    p = sequence(clip("a", 0, 10), clip("b", 10, 20, 32))
    q = run(p, "roll", id="a", delta=-3)
    left, right = q["clips"]
    assert left["stop"] == right["start"] == 7 and right["stop"] == 20
    assert e.position(q, right, 10) == 32
    assert m.diff(p, q) == {"V1": [[7, 10]]}


def test_v864_slip():
    """仅滑移素材入出点|倒放滑移不移动记录时窗，过头时拒绝|代理与母版重定位"""
    p = sequence(clip("x", 0, 10, 22, speed=-1))
    assert run(p, "slip", id="x", delta=3)["clips"][0] == clip(
        "x", 0, 10, "19", speed=-1
    )
    with pytest.raises(ValueError):
        run(p, "slip", id="x", delta=20)


def test_v865_slide():
    """滑动中镜并补偿前后两镜|三段总长守恒，右镜补偿入点|多层叠化联动"""
    p = sequence(clip("a", 0, 8), clip("b", 8, 14), clip("c", 14, 23))
    q = run(p, "slide", id="b", delta=4)
    assert [(c["start"], c["stop"], c["src"]) for c in q["clips"]] == [
        (0, 12, 12),
        (12, 18, 12),
        (18, 23, "16"),
    ]


def test_v866_lift():
    """提取区间保留空白|跨三镜精确裁去中段且后镜保留原帧|嵌套轨区间选择"""
    p = sequence(clip("a", 0, 8), clip("b", 8, 14), clip("c", 14, 23))
    q = run(p, "lift", track="V1", start=3, stop=16)
    assert q["clips"] == [clip("a", 0, 3), clip("c", 16, 23, "14")]


def test_v867_close():
    """关闭轨内空隙|移动后半轨，拒绝合并含有效画面的区间|跨轨空隙建议"""
    p = sequence(clip("a", 0, 8), clip("b", 14, 23))
    q = run(p, "close", track="V1", start=8, stop=14)
    assert q["clips"][1] == clip("b", 8, 17)
    with pytest.raises(ValueError):
        run(p, "close", track="V1", start=7, stop=14)


def test_v868_overwrite():
    """覆盖剪辑保留尾段源地址|内嵌覆盖不吞尾段，检查半速子帧|跨轨覆盖预览"""
    p = sequence(clip("m", 0, 20, speed="1/2"))
    q = run(p, "overwrite", clip=clip("detail", 6, 9))
    assert e.ledger(q)["V1"][-1] == clip("m.tail", 9, 20, "33/2", speed="1/2")


def test_v869_insert():
    """插入剪辑保留被切片及后续素材|插入后核查源连续与后镜偏移|重套多层同期声"""
    p = sequence(clip("a", 0, 10), clip("b", 10, 14))
    q = run(p, "insert", clip=clip("new", 5, 9))
    rows = e.ledger(q)["V1"]
    assert [c["start"] for c in rows] == [0, 5, 9, 14]
    assert rows[2]["src"] == "17" and rows[3]["stop"] == 18


def test_v870_undo():
    """版本绑定交易及条件撤销|回放原操作后才允许撤销，拒绝覆盖后改稿|多端持久化历史"""
    p = sequence(clip("x", 0, 10))
    ops = [
        {"op": "split", "id": "x", "at": 6, "right": "y"},
        {"op": "slip", "id": "y", "delta": 2},
    ]
    q = e.edit(p, ops, e.signature(p))
    assert e.undo(q, p, ops) == p
    with pytest.raises(ValueError):
        e.edit(q, ops, e.signature(p))
    q["clips"][0]["label"] = "recent"
    with pytest.raises(ValueError):
        e.undo(q, p, ops)


def test_v871_dissolve():
    """跨切点叠化双源读取表|奇数帧叠化端点及右镜前余量不足反例|真实线性光合成"""
    a, b = clip("a", 0, 10), clip("b", 10, 20)
    p = sequence(a, b)
    rows = m.dissolve(p, a, b, 5)
    assert rows[0]["source_b"] == "10"
    assert [x["blend"] for x in rows] == [0, 0.25, 0.5, 0.75, 1]
    b["src"] = 1
    with pytest.raises(ValueError):
        m.dissolve(p, a, b, 5)


def test_v872_curve():
    """避免关键帧插值过冲|极短上坡接长平段及反向下坡均不越界|贝塞尔手柄编辑"""
    ys = m.smooth([(0, 2), (1, 8), (13, 8), (31, 0)], range(32))
    assert max(ys) == 8 and min(ys) == 0
    assert ys[14] > ys[20] > ys[30] and ys[5] == 8


def test_v873_focus():
    """按镜重置屈光度拉焦|核对调焦中点和硬切后焦距突变|实拍镜头刻度校准"""
    v = m.focus([[(0, 1), (2, 4)], [(3, 12), (4, 3)]])
    assert v == pytest.approx([1, 1.6, 4, 12, 3])
    with pytest.raises(ValueError):
        m.focus([[(0, 0), (1, 1)]])


def test_v874_ramp():
    """解析积分变速坡道并处理停帧倒放|中点积分守恒，拒绝回扫越界|时域滤波与运动补偿"""
    assert m.ramp(2, [(0, 1), (2, 0), (3, 0), (5, -1)], 6) == [
        "2",
        "11/4",
        "3",
        "3",
        "11/4",
        "2",
    ]
    with pytest.raises(ValueError):
        m.ramp(1, [(0, -1), (4, -1)], 10)


def test_v875_voiceclock():
    """句轨绝对样点定位|非整除帧率长片相邻句边界共享同一样点|多声道母带"""
    p = sequence(clip("a", 100000, 100001, 0, "A1"), clip("b", 100001, 100006, 0, "A1"))
    p["fps"] = p["assets"]["mill"]["fps"] = "30000/1001"
    cues = m.cue_map(p)
    assert cues["a"] == (160160000, 160161602, 0)
    assert cues["b"][0] == cues["a"][1]


def test_v876_pickup():
    """补录边界吸附过零点|同距选幅差小的拼接点，单极信号拒绝|听感复核"""
    assert m.zero_cross([-4, 5, 1, -1], 2, 1) == 3
    with pytest.raises(ValueError):
        m.zero_cross([1, 2, 3], 1, 1)


def test_v877_crossfade():
    """等功率音频交叉淡化|验证中点增益并阻止同相叠加削顶|多轨相位测量"""
    assert m.crossfade([1, 100, 100, 100], [100, 100, 100, 2], 3) == [
        1,
        100,
        141,
        100,
        2,
    ]
    with pytest.raises(ValueError):
        m.crossfade([30000] * 3, [30000] * 3, 3)


def test_v878_duck():
    """依据句窗压低环境声|相邻窗重叠取较深衰减且不重复相乘|环境声与配音主观平衡"""
    assert m.duck([100] * 9, [(2, 5), (4, 7)], 2, 2, 0.4) == [
        100,
        70,
        40,
        40,
        40,
        40,
        40,
        70,
        100,
    ]


def test_v879_captionbreak():
    """考虑全角、组合音标与中文标点的换行|避免句号挂行首，组合音标不占额外列|实装字库宽度和复杂文字"""
    assert m.wrap("磨机。A吨", 4) == ["磨机。", "A吨"]
    assert m.wrap("e\u0301qx", 2) == ["e\u0301q", "x"]


def test_v880_subtitles():
    """SRT 和 WebVTT 同源导出|精确毫秒、不同分隔符与富文本转义|外部字幕播放器一致性"""
    p = sequence(clip("c", 1, 24, track="T1", label="X < 4"))
    assert "00:00:00.042 --> 00:00:01.000\nX &lt; 4" in m.captions(p)
    assert m.captions(p, vtt=False).startswith("1\n00:00:00,042")


def test_v881_invalidate():
    """分轨判断源变更和纯文案更改|字幕变化不污染视频缓存，素材换版按引用失效|真实渲染队列接入"""
    p = sequence(clip("s", 0, 7), clip("t", 2, 6, track="T1", label="old"))
    q = deepcopy(p)
    q["clips"][1]["label"] = "new"
    assert set(m.diff(p, q)) == {"T1"}
    q["assets"]["mill"]["sha256"] = "b" * 64
    assert set(m.diff(p, q)) == {"V1", "T1"}


def test_v882_transition_dirty():
    """脏区经相交转场递推扩展|两级转场传播且不污染仅端点接触的其他叠化|嵌套特效依赖"""
    assert m.expand([[50, 60]], 110, [[57, 66], [65, 80], [80, 100], [0, 5]]) == [
        [50, 80]
    ]


def test_v883_occlusion():
    """扣除已证实完全不透明且不变的覆盖段|跨越两个脏区的遮挡及内部小窗相减|自动推断透明度"""
    assert m.visible([[1, 9], [10, 21]], [[3, 4], [7, 15], [19, 30]]) == [
        [1, 3],
        [4, 7],
        [15, 19],
    ]


def test_v884_notes():
    """按源帧重挂旧审片意见|重复源列出全部候选，冻结段保留范围|人工解决多义帧"""
    p = sequence(clip("x", 0, 10, 10))
    q = sequence(clip("y", 10, 20, 19, speed=-1), clip("hold", 22, 32, 14, speed=0))
    assert m.reanchor(p, q, "x", 4) == [[15, 16], [22, 32]]
    q["assets"]["mill"]["sha256"] = "c" * 64
    assert not m.reanchor(p, q, "x", 4)


def test_v885_graph():
    """按依赖拓扑安排重建|旁白补录仅触发混音和成片，环形依赖拒绝|真实作业执行和取消"""
    deps = {
        "narr": [],
        "music": [],
        "mix": ["music", "narr"],
        "picture": [],
        "movie": ["mix", "picture"],
    }
    assert m.rebuild_order(deps, ["narr"]) == ["narr", "mix", "movie"]
    deps["narr"] = ["movie"]
    with pytest.raises(ValueError):
        m.rebuild_order(deps, ["mix"])


def test_v886_chunks():
    """按镜切分脏区并预读上下文|核心无重复，预读不跨切点|多机分块调度"""
    jobs = m.chunks([[4, 18]], [12], 24, 5, 3)
    assert [j["core"] for j in jobs] == [[4, 9], [9, 12], [12, 17], [17, 18]]
    assert [j["read"] for j in jobs] == [[1, 12], [6, 12], [12, 20], [14, 21]]


def test_v887_resume():
    """断点复用核对版本、窗口和实体摘要|同长替换或旧版本均不能跳过重跑|远程收据可信来源"""
    jobs = m.chunks([[0, 8]], [], 8, 4)
    version = "3" * 64
    keys = [e.signature([version, j]) for j in jobs]
    receipts = dict.fromkeys(keys, sha256(b"good"))
    blobs = {keys[0]: b"good", keys[1]: b"lost"}
    assert m.pending(jobs, receipts, blobs, version) == jobs[1:]
    assert m.pending(jobs, receipts, blobs, "2" * 64) == jobs


def test_v888_seams():
    """同镜相邻 RGB 跳变检查|保留镜内跳变告警并排除合法切点|运动补偿及实片阈值标定"""
    images = [Image.new("RGB", (10, 10), (x, x, x)) for x in (10, 11, 200, 0, 1)]
    assert m.seams(images, [3], 100) == [(2, 189)]


def test_v889_outside():
    """局部补录外样点逐字节保护|只修改单个许可样点可过，越界一字节拒绝|有损编码器重写差异"""
    data = bytes(10)
    assert m.protected(data, b"\0\0xx" + bytes(6), [[1, 2]])
    with pytest.raises(ValueError):
        m.protected(data, b"\0\0xxx" + bytes(5), [[1, 2]])


def test_v890_merge():
    """三方合并并行剪辑稿|分镜独立修改可合并，同镜异改及合并后重叠均拒绝|跨站实时协作"""
    p = sequence(clip("x", 0, 10), clip("y", 12, 17))
    left = run(p, "slip", id="x", delta=1)
    right = run(p, "slip", id="y", delta=3)
    assert [x["src"] for x in m.merge(p, left, right)["clips"]] == ["13", "15"]
    with pytest.raises(ValueError):
        m.merge(p, left, run(p, "slip", id="x", delta=3))
    left = deepcopy(p)
    left["clips"][0]["stop"] = 12
    right["clips"][1]["start"] = 11
    with pytest.raises(ValueError):
        m.merge(p, left, right)


def test_v891_edl():
    """主轨 CMX 风格离线剪辑单|核对源与记录时码并拒绝降级导出变速镜头|第三方 NLE 实机导入"""
    p = sequence(clip("a", 0, 24, 48))
    assert "00:00:02:00 00:00:03:00 00:00:00:00 00:00:01:00" in d.edl(p)
    p["clips"][0]["speed"] = 2
    with pytest.raises(ValueError):
        d.edl(p)


def test_v892_sheet():
    """多轨交接 CSV 保留组与速度分数|读取含逗号和公式开头的标签，核对防误执行|办公工具跨平台验证"""
    p = sequence(clip("x", 0, 10, label="=SUM(A1,A2)", group="g", speed="2/3"))
    row = next(csv.DictReader(io.StringIO(d.sheet(p))))
    assert (
        row["label"] == "'=SUM(A1,A2)" and row["group"] == "g" and row["step"] == "2/3"
    )


def test_v893_stem():
    """句级 WAV 精确拼接与留白|裁掉源头部按样点重建，篡改同长音源拒绝|高位深和多声道重录"""
    data = wave_data(bytes(4000) + b"\1\0" * 2000, 48000)
    p = sequence(clip("a", 1, 2, 1, "A1"))
    p["assets"]["mill"]["sha256"] = sha256(data)
    assert d.unpack(d.stem(p, {"mill": data}))[2] == bytes(4000) + b"\1\0" * 2000
    with pytest.raises(ValueError):
        d.stem(p, {"mill": data[:-1] + b"\1"})


def test_v894_inventory():
    """交接物清单逐文件绑定角色与摘要|拒绝大小写碰撞和越级路径|第三方签名验证"""
    assert d.inventory({"a": b"abc"}, {"a": "timeline"})["a"]["size"] == 3
    with pytest.raises(ValueError):
        d.inventory({"a": b"x", "A": b"y"}, {"a": "video", "A": "audio"})
    with pytest.raises(ValueError):
        d.inventory({"../a": b"abc"}, {"../a": "video"})


def test_v895_review():
    """离线分镜审阅页按镜联动文本|跨切点旁白在对应两镜显示，标签转义|屏幕阅读器实测"""
    p = sequence(
        clip("wide", 0, 10),
        clip("close", 10, 20),
        clip("t", 9, 14, track="T1", label="<script>"),
    )
    page = d.review(p)
    assert (
        page.count("&lt;script&gt;") == 2
        and "<script>" not in page
        and 'href="#close"' in page
    )


def test_v896_chapters():
    """按主轨输出可跳转章节|保留章节空档并回退无标题镜头代号|平台章节导入"""
    p = sequence(clip("x", 0, 24, label="入料"), clip("y", 48, 72))
    assert "00:00:01.000\n入料\n\n00:00:02.000 --> 00:00:03.000\ny" in d.chapters(p)


def test_v897_relink():
    """离线重连以文件内容匹配多候选|同名错片不采用，异名同内容全部列出|异机介质实测"""
    p = sequence(clip("a", 0, 5))
    p["assets"]["mill"]["sha256"] = sha256(b"real")
    assert d.relink(p, {"mill": b"fake", "backup": b"real", "B": b"real"}) == {
        "mill": ["B", "backup"]
    }


def test_v898_reopen():
    """从外部固定的清单摘要离线复开|拒绝换稿后同步改写清单及冒用交接角色|外部保管与独立见证"""
    p = sequence(clip("a", 0, 10))
    files = {"timeline.json": json.dumps(p).encode()}
    manifest = d.inventory(files, {"timeline.json": "timeline"})
    expected = e.signature(manifest)
    assert d.reopen(files, manifest, expected) == p
    bad = d.inventory(files, {"timeline.json": "audio"})
    with pytest.raises(ValueError):
        d.reopen(files, bad, e.signature(bad))
    files["timeline.json"] += b" "
    with pytest.raises(ValueError):
        d.reopen(files, d.inventory(files, {"timeline.json": "timeline"}), expected)


def test_v899_camera_audio():
    """从机位帧表与裁剪旧句轨建立分镜|镜号从一转零，补不足一帧的静音须与原轨逐样点一致|真实渲染像素对应"""
    log = [
        {
            "frame": i + 1,
            "view": "left" if i < 3 else "right",
            "distance": 2,
            "lens": 22,
        }
        for i in range(6)
    ]
    voice = wave_data(b"\1\0" * 3600, 48000)
    original = wave_data(bytes(4000) + b"\1\0" * 3600 + bytes(12800), 48000)
    meta = {
        "fps": 24,
        "rate": 48000,
        "length": 12000,
        "audio": sha256(original),
        "rows": [
            {
                "id": 1,
                "source_frames": [0, 3],
                "frames": [1, 3],
                "samples": 6000,
                "trim": [2400, 0],
                "audio": sha256(voice),
                "text": "样例",
            }
        ],
    }
    p = d.production(json.dumps(log).encode(), meta, {"voice01": voice}, original)
    assert [x["start"] for x in e.ledger(p)["V1"]] == [0, 3]
    assert p["assets"]["voice01"]["silent_tail"] == 400
    assert p["clips"][0]["group"] == p["clips"][2]["group"]
    q = run(p, "slip", id="shot001", delta=1)
    assert d.view_conflicts(q, e.ledger(q)["V1"]) == [
        {"clip": "shot001", "range": [2, 3], "expected": "left", "actual": "right"}
    ]
    q["clips"][0].update(src=4, speed=-1)
    assert d.view_conflicts(q, e.ledger(q)["V1"])[0]["range"] == [0, 2]
    other = original[:-1] + b"\1"
    with pytest.raises(ValueError, match="原轨"):
        d.production(
            json.dumps(log).encode(),
            dict(meta, audio=sha256(other)),
            {"voice01": voice},
            other,
        )


def test_v900_offline_command(tmp_path, monkeypatch, capsys):
    """离线编辑命令输出增量复验包|落盘复开、禁止覆盖、同长替换失败，复算实际脏帧|跨机复开、真实独立签收"""
    monkeypatch.setattr(cli, "checked_volume", lambda: tmp_path)
    folder = tmp_path / "projects"
    folder.mkdir()
    out = folder / "out"
    p = sequence(clip("a", 0, 48), clip("b", 48, 106))
    (folder / "p").write_text(json.dumps(p))
    (folder / "r").write_text(
        json.dumps(
            {
                "base": e.signature(p),
                "operations": [{"op": "slip", "id": "b", "delta": 3}],
            }
        )
    )
    args = ["edit", str(folder / "p"), str(folder / "r"), str(out)]
    cli.main(args)
    result = json.loads(capsys.readouterr().out)
    assert result["dirty_frames"] == 58 and not result["signed_off"]
    verify = ["verify", str(out), result["manifest"]]
    cli.main(verify)
    assert json.loads(capsys.readouterr().out)["revision"] == result["revision"]
    with pytest.raises(ValueError):
        cli.main(args)
    page = out / "review.html"
    page.write_bytes(page.read_bytes()[:-1] + b"!")
    with pytest.raises(ValueError):
        cli.main(verify)
