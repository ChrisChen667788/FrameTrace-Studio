"""Restricted studio direction for nominal workshop solids. No Blender dependency."""

import json
import math
import re
from copy import deepcopy

BRIEFS = {
    401: "法兰接管。六个螺栓孔、管口内壁和法兰盘厚度要分明，兼顾轮廓与底盘。",
    404: "换热器错排管板。四排共十二个孔，需看出相邻排的半节距偏移，板边与孔壁可辨。",
}
SCHEMA = "frametrace.studio.v1"


def baseline(step):
    """Fixed three-point studio rig, independent of any model output."""
    elevation = 30 if step == 401 else 48
    return {
        "intent": "中性灰摄影棚三点布光，匀速感环绕展示外观。",
        "stage": {
            "style": "floor",
            "base": "#373f49",
            "accent": "#92a3b8",
            "world": 0.25,
        },
        "finish": {
            "color": "#ccd0d5",
            "metal": 0.88,
            "rough": 0.32,
            "grain": "satin",
            "strength": 0.12,
        },
        "lights": [
            [-50, 50, 1.00, 1.3, 1.8, "#fff4e9"],
            [52, 30, 0.45, 1.5, 1.4, "#e7f0ff"],
            [145, 55, 1.2, 1.0, 1.6, "#f5faff"],
        ],
        "camera": [
            [-22, elevation + 6, 65, 0.72],
            [1, elevation, 65, 0.76],
            [24, elevation - 4, 65, 0.72],
        ],
    }


def inspection(step):
    """High-angle deterministic benchmark under the same extended review limits."""
    plan = baseline(step)
    # Use the same azimuth and world lighting as the fixed shot. A long
    # focal length reduces perspective, making parallel bores easier to see.
    for key, elevation, fill in zip(
        plan["camera"], (60, 85, 60), (0.76, 0.86, 0.76), strict=True
    ):
        key[1:] = [elevation, 110, fill]
    plan["intent"] = "固定规则对照。长焦、近轴俯视和大画幅占比优先呈现孔阵列。"
    return validate(plan)


def make_prompt(step, dimensions):
    if step not in BRIEFS:
        raise ValueError("未支持的工坊实体")
    return f"""请以工业产品摄影导演身份，为一个真实三维摄影棚给出唯一的可拍摄方案，只返回单个 JSON 对象，禁止 Markdown、代码、其它属性及文字说明。
拍摄对象为标称教学模型。{BRIEFS[step]} 参数（长度 mm，数量为个）：{json.dumps(dimensions, sort_keys=True)}。物体竖直轴 Z，放在水平地面，背景无限延伸。主体与工程数据不可变。
目标：精密工业品广告，层次干净，轮廓、金属细节和孔壁可读，主光与长条柔光反射塑形，避免死黑和过曝。3 秒单镜、16:9、24 fps。首尾都有信息，镜头中间为封面。固定灯位，镜头平顺，首尾方位变化 18–66 度。不要加字。
严格按如下结构返回，所有数值均为 JSON 数字，所有颜色为 #RRGGBB 的 sRGB。字段说明中的取值范围均含端点。
{{"intent":"用中文简述画面策略，最多100字",
"stage":{{"style":"floor 或 podium 或 halo 三选一","base":"地面颜色","accent":"底座细边颜色","world":环境亮度0.06到0.6}},
"finish":{{"color":"金属本色","metal":金属度0.65到1,"rough":粗糙度0.16到0.52,"grain":"satin 或 brushed 或 turned 三选一","strength":微纹强度0到0.45}},
"lights":[主光数组,补光数组,轮廓光数组],
"camera":[起点数组,封面数组,终点数组]}}
stage 中 floor 为哑光地面，podium 为低矮圆台，halo 在圆台沿边增加一道发光细线。satin 为缎面，brushed 为线性拉丝，turned 为车削纹。三个灯为矩形面光源，各数组依次为 [相对封面机位的方位角-180到180,仰角8到86,相对功率0.18到2.5,宽度0.12到2.6,高度0.12到2.6,"#RRGGBB"]，尺寸单位是物体最大边。功率1为正常主光，灯距固定。建议至少一盏灯从后上方刻出金属边缘。
三个相机数组依次为 [绝对方位角-135到135,仰角14到70,焦距45到110毫米,适配画幅占比0.63到0.86]。0度机位位于物体正前方，正角度向右。方位必须单向递增或单向递减，两段变化均至少5度，相邻仰角差不超过25度。机位距离由程序按真实投影求解。"""


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("导演稿存在重复字段")
    return data


def parse(text):
    if not isinstance(text, str) or len(text.encode("utf-8")) > 16384:
        raise ValueError("导演稿须为 16 KiB 以内的 JSON")
    try:
        data = json.loads(text, object_pairs_hook=_unique)
    except (json.JSONDecodeError, RecursionError):
        raise ValueError("导演稿必须是独立的 JSON 对象") from None
    return validate(data)


def _fields(obj, expected):
    if type(obj) is not dict or set(obj) != set(expected.split()):
        raise ValueError("导演字段须完整，不接受未知属性")


def _number(x, a, b):
    if type(x) not in (int, float) or not a <= x <= b or not math.isfinite(x):
        raise ValueError(f"导演数值应在 {a} 至 {b} 之间")


def _color(x):
    if not isinstance(x, str) or re.fullmatch("#[a-fA-F0-9]{6}", x) is None:
        raise ValueError("颜色应为十六进制 RGB")


def _vector(row, bounds, light=False):
    if type(row) is not list or len(row) != len(bounds) + int(light):
        raise ValueError("机位或灯光参数个数不符")
    for i, (lo, hi) in enumerate(bounds):
        _number(row[i], lo, hi)
    if light:
        _color(row[-1])


def validate(data):
    _fields(data, "intent stage finish lights camera")
    intent = data["intent"]
    if (
        type(intent) is not str
        or not intent.strip()
        or len(intent) > 100
        or not intent.isprintable()
    ):
        raise ValueError("导演意图需为 1–100 个可显示字符")
    s = data["stage"]
    _fields(s, "style base accent world")
    if s["style"] not in ("floor", "podium", "halo"):
        raise ValueError("不支持的影棚")
    _color(s["base"])
    _color(s["accent"])
    _number(s["world"], 0.06, 0.6)
    f = data["finish"]
    _fields(f, "color metal rough grain strength")
    _color(f["color"])
    _number(f["metal"], 0.65, 1)
    _number(f["rough"], 0.16, 0.52)
    _number(f["strength"], 0, 0.45)
    if f["grain"] not in ("satin", "brushed", "turned"):
        raise ValueError("不支持的表面纹理")
    for key in ["lights", "camera"]:
        if type(data[key]) is not list or len(data[key]) != 3:
            raise ValueError("需要三盏灯和三个机位")
    for row in data["lights"]:
        _vector(
            row, [(-180, 180), (8, 86), (0.18, 2.5), (0.12, 2.6), (0.12, 2.6)], True
        )
    a, b, c = data["camera"]
    for row in (a, b, c):
        _vector(row, [(-135, 135), (14, 85), (45, 110), (0.63, 0.86)])
    if not 18 <= abs(c[0] - a[0]) <= 66 or (b[0] - a[0]) * (c[0] - b[0]) <= 0:
        raise ValueError("运镜需单向，方位跨度 18–66 度")
    for i, j in ((a, b), (b, c)):
        if abs(i[0] - j[0]) < 5 or abs(i[1] - j[1]) > 25:
            raise ValueError("相邻机位角度不合规")
    return deepcopy(data)


def camera_at(points, t):
    """C1 monotone cubic in each half. Zero end speeds, no tap on the middle key."""
    _number(t, 0, 1)
    result = []
    for a, b, c in zip(*points, strict=True):
        x, y = b - a, c - b
        m = 2 * x * y / (x + y) if x * y > 0 else 0
        l, r, lm, rm, u = (a, b, 0, m, 2 * t) if t <= 0.5 else (b, c, m, 0, 2 * t - 1)
        result.append(
            l
            + (r - l) * u * u * (3 - 2 * u)
            + lm * u * (1 - u) ** 2
            - rm * u * u * (1 - u)
        )
    return result


def refine_prompt(step, dimensions, previous, poses):
    """Recompute only numerical diagnostics. Never include filenames or a previous free text in a request."""
    from .scene_visibility import sightlines

    data = validate(previous)
    if not isinstance(poses, list) or len(poses) != 72:
        raise ValueError("需要原始 72 帧相机路径")
    feedback = []
    for idx, control in zip((0, 36, 71), data["camera"], strict=True):
        pose = poses[idx]
        if (
            not isinstance(pose, dict)
            or pose.get("frame") != idx + 1
            or [pose.get(k) for k in ("azimuth", "elevation", "lens", "fill")]
            != control
        ):
            raise ValueError("上轮相机控制点与导演稿不符")
        _vector(pose.get("position"), [(-10, 10)] * 3)
        feedback.append(sightlines(step, dimensions, pose))
    del data["intent"]
    prior = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    stats = json.dumps(feedback, ensure_ascii=False, separators=(",", ":"))
    return (
        make_prompt(step, dimensions).replace("仰角14到70", "仰角14到85")
        + "\n复审任务：迭代上一次方案。只输出完整新导演稿，不要复述诊断。"
        + "\n上次的参数："
        + prior
        + "\n依据上次首帧、封面、末帧的射线计算，依次为："
        + stats
        + "\nvisible_centers 是视线未受阻的孔口中心数，min_minor_px 为全高清可见孔口最小投影短径，bottom_visible_pct 是沿视线能看到的孔底出口采样点比例，越高越容易说明贯通关系。"
        + "\n封面必须同时看清所有孔，尽量增大最小短径和可见出口比例。已允许更陡的俯视角，实际透视会令后排孔被遮挡。首尾保留较低机位展示厚度。按几何尺寸推算。"
        + "\n第二个目标是拉开金属与环境的反差，尝试深色影棚、可识别的明暗反射带和克制的边缘色。避免表面漂白。请同时审视场景、表面纹理、灯光和运镜。"
    )


def camera_only(step, proposal):
    """Use the proposed lens and trajectory, retaining a physically fixed control rig."""
    rig = baseline(step)
    path = validate(proposal)["camera"]
    # Lights are specified relative to the middle camera, so compensate for
    # its new heading before comparing materials and studio illumination.
    delta = rig["camera"][1][0] - path[1][0]
    for light in rig["lights"]:
        light[0] = (light[0] + delta + 180) % 360 - 180
    rig["camera"] = path
    rig["intent"] = "单独替换机位，保留基准场景、金属与世界坐标中的灯位。"
    return validate(rig)
