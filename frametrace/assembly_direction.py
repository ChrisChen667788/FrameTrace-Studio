"""Bounded art direction for two mechanical demonstrations. No client data in prompts."""

from __future__ import annotations

import json
import math
from copy import deepcopy

from .scene_direction import _color, _fields, _number, _unique, _vector

N = 96
FPS = 24
TITLES = {
    "mill": "湿式球磨机。斜侧高位从磨矿系统推进至筒身与驱动端，避免让金属粉尘面变成镜面。主机暖灰，端环氧化红，栏杆安全黄。",
    "turbine": "拆检状态的汽轮机通流段。由下半汽缸、隔板和检修架推进至慢转的银色叶列。叶缘需要长条反射，轴颈与铸造机壳必须有区别。",
}


def prompt(kind):
    return f"""为一段独立的 4 秒工业机械展示片设计一份能交给摄影组的三维导演稿。只输出以下 JSON 对象，不得有代码、注释或额外属性。
题目：{TITLES[kind]}
风格：真实检修车间，结构空间有纵深，尽量中性金属与克制的冷暖反差，主次清晰，不加文字。不得改变机构、速度和零件。摄影轨道已由现场约束确定，方向从总览过渡到机械细节，你控制推进曲线、焦距和俯仰高度。设备旋转为教学慢放。
{{"intent":"中文策略，最多100字","hall":{{"wall":"#RRGGBB","floor":"#RRGGBB","window":"#RRGGBB","practical":"#RRGGBB","ambient":0.18,"window_strength":3.0}},"surface":{{"cast_rough":0.46,"polished_rough":0.27,"grain":0.14,"wear":0.15}},"lights":[主光数组,补光数组,逆光数组,顶光数组],"move":[起幅数组,中段前控制数组,中段后控制数组,落幅数组]}}
示例数字可调整。颜色为 sRGB。hall 为远墙、地坪、天窗、车间条灯，环境亮度 0.08–0.38，天窗发光强度 1–6。铸件粗糙度 0.35–0.62，精加工面粗糙度 0.17–0.36，微纹强度 0.04–0.28，表面粗糙度变化 0.03–0.30。
四盏矩形灯均为 [相对相机方位度,仰角度,相对亮度,相对宽,相对高,"#RRGGBB"]。方位角依次限制为 -80到-20、20到88、115到175、-180到180，仰角分别 25–70、12–55、20–68、70–88。亮度各 0.25–1.8，宽高分别各 0.1–1.8（以主体宽度为1），1为典型亮度，补光弱于主光。
四个三次贝塞尔控制数组为 [轨道进度,焦距毫米,高度偏移]。轨道进度依次为 0、0.08至0.38、0.62至0.92、1；各点焦距 44–56 毫米，相邻差最多 6 毫米；各点高度偏移 -0.06 至 0.08，以主体宽度为1。连续单镜头，无切镜。"""


def standard(kind):
    if kind not in TITLES:
        raise ValueError("未知装配")
    return {
        "intent": "沿检修侧轨道，从装配关系推向运动细节，保留机械识别色。",
        "hall": {
            "wall": "#334351",
            "floor": "#444D55",
            "window": "#C6DAED",
            "practical": "#FFDCAC",
            "ambient": 0.2,
            "window_strength": 3.8,
        },
        "surface": {
            "cast_rough": 0.48,
            "polished_rough": 0.24,
            "grain": 0.13,
            "wear": 0.14,
        },
        "lights": [
            [-48, 50, 1.12, 1.22, 0.52, "#FFE8D3"],
            [53, 29, 0.5, 1, 0.9, "#DBE9FF"],
            [142, 35, 1.4, 1.18, 0.25, "#C4DEFF"],
            [24, 80, 0.62, 1.18, 0.24, "#FFFAF0"],
        ],
        "move": [[0, 47, 0], [0.19, 49, 0.01], [0.79, 50, 0.0], [1, 53, 0]],
    }


def parse(text):
    if not isinstance(text, str) or len(text.encode()) > 16384:
        raise ValueError("导演稿须为 16 KiB 以内的 JSON")
    try:
        data = json.loads(text, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError("需要纯 JSON 导演稿") from None
    _fields(data, "intent hall surface lights move")
    intent = data["intent"]
    if (
        type(intent) is not str
        or not intent.strip()
        or len(intent) > 100
        or not intent.isprintable()
    ):
        raise ValueError("请填写可显示的导演意图")
    h = data["hall"]
    _fields(h, "wall floor window practical ambient window_strength")
    for k in ("wall", "floor", "window", "practical"):
        _color(h[k])
    _number(h["ambient"], 0.08, 0.38)
    _number(h["window_strength"], 1, 6)
    s = data["surface"]
    _fields(s, "cast_rough polished_rough grain wear")
    for k, lo, hi in [
        ("cast_rough", 0.35, 0.62),
        ("polished_rough", 0.17, 0.36),
        ("grain", 0.04, 0.28),
        ("wear", 0.03, 0.30),
    ]:
        _number(s[k], lo, hi)
    for key in ("lights", "move"):
        if type(data[key]) is not list or len(data[key]) != 4:
            raise ValueError("需要四盏灯和四个轨道控制点")
    for row, az, el in zip(
        data["lights"],
        [(-80, -20), (20, 88), (115, 175), (-180, 180)],
        [(25, 70), (12, 55), (20, 68), (70, 88)],
        strict=True,
    ):
        _vector(row, [az, el, (0.25, 1.8), (0.1, 1.8), (0.1, 1.8)], True)
    if data["lights"][1][2] >= data["lights"][0][2]:
        raise ValueError("补光应弱于主光")
    for i, (point, bound) in enumerate(
        zip(data["move"], [(0, 0), (0.08, 0.38), (0.62, 0.92), (1, 1)], strict=True)
    ):
        _vector(point, [bound, (44, 56), (-0.06, 0.08)])
        if i and abs(point[1] - data["move"][i - 1][1]) > 6:
            raise ValueError("焦距变化过快")
    return deepcopy(data)


def cubic(points, t):
    _number(t, 0, 1)
    a = 1 - t
    weights = (a**3, 3 * a * a * t, 3 * a * t * t, t**3)
    return [
        math.fsum(c * w for c, w in zip(axis, weights, strict=True))
        for axis in zip(*points, strict=True)
    ]


# Demonstration rails are scoped to the supported assembly conventions.
# All positions are metres in Z-up world coordinates. Targets mark design
# features, not arbitrary coordinates from generated text.
RAILS = {
    "mill": (
        [(15.2, 30, 14.8), (6, 22, 10.8), (4.2, 16, 8.7), (9.3, 10.35, 7.9)],
        [(-1.4, 0, 3.75), (-0.6, 0, 3.72), (0.85, 0, 3.5), (2.05, 0.85, 3.65)],
        9.0,
    ),
    "turbine": (
        [(9.4, 15.4, 9.9), (5.5, 11.2, 7.8), (0.8, 8.2, 4.1), (-3.3, 6.55, 2.38)],
        [(0, 1.5, 1.42), (0.1, 2.45, 1.43), (-0.28, 3.32, 1.48), (-0.88, 3.35, 1.52)],
        5.0,
    ),
}


DRIVE_RAIL = (
    [(-0.1, 6.0, 5.44), (0.35, 4.9, 5.02), (1.08, 3.76, 4.56), (1.64, 3.44, 3.86)],
    [(3.34, 2.78, 3.0), (3.34, 2.91, 2.85), (3.34, 2.96, 2.72), (3.34, 2.98, 2.69)],
    1.5,
)


def poses(kind, plan, *, drive=False):
    if drive and kind != "mill":
        raise ValueError("仅球磨机提供虚拟齿轮观察机位")
    origin, target, size = DRIVE_RAIL if drive else RAILS[kind]
    result = []
    for idx in range(N):
        t = idx / (N - 1)
        progress, focal, offset = cubic(plan["move"], t)
        position = cubic(origin, progress)
        position[2] += offset * size
        focus = cubic(target, progress)
        result.append(
            {
                "frame": idx + 1,
                "position": position,
                "target": focus,
                "lens": focal,
                "distance": math.dist(position, focus),
            }
        )
    return result
