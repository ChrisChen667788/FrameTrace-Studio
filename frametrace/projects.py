"""Typed input, source binding and impact rules for local projects."""

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import cad


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Shot(Record):
    id: str = Field(pattern=r"^S\d{2}$")
    title: str = Field(min_length=1, max_length=18)
    text: str = Field(min_length=1, max_length=80)
    narration: str = Field(min_length=1, max_length=100)
    quote: str = Field(min_length=1, max_length=300)
    source: str = Field(min_length=1, max_length=25)
    locked: bool = False
    asset: str = Field(default="", pattern=r"^(?:[0-9a-f]{64}\.(?:png|mp4))?$")


    caption: str = Field(default="",max_length=100)
    lexicon: dict[str,str] = Field(default_factory=dict,max_length=12)
    wpm: int = Field(default=195,ge=120,le=260,strict=True)
    lead: int = Field(default=5,ge=0,le=120,strict=True)
    tail: int = Field(default=5,ge=0,le=120,strict=True)
    window: int = Field(default=0,ge=0,le=1440,strict=True)
    motion: Literal["auto","steps","indexer"] = "auto"
    in_frame: int = Field(default=0,ge=0,le=2879,strict=True)
    note: str = Field(default="",max_length=140)
    origin: str = Field(default="", pattern=r"^(?:[0-9a-f]{32}:R\d+:(?:S\d{2}(?:\[\d+:\d+\])?|card))?$")

    @model_validator(mode="after")
    def timing(self):
        if self.window and self.window<72:
            raise ValueError("固定时窗至少 72 帧，自动使用 0")
        if self.in_frame and not self.asset.endswith('.mp4'):
            raise ValueError("入点只用于视频插片")
        if self.asset and self.motion!="auto":
            raise ValueError("请移除插片再选择动效")
        if self.motion=="steps" and len([p for p in re.split(r"[；。，、！？;!?]",self.text) if p.strip()])<2:
            raise ValueError("逐项展示须有两条以上短句，请用逗号或句号分隔")
        for word,read in self.lexicon.items():
            if not word or not read or len(word)>24 or len(read)>32 or any(c in word+read for c in "\n\r\x00="):
                raise ValueError("请使用非空的一行术语与读法，最长分别为 24 和 32 字")
        if any('\x00' in v for v in [self.caption,self.note,self.narration,self.text]):
            raise ValueError("文案中不能有空字符")
        return self


class Pin(Record):
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    value: float = Field(gt=0, le=5000)


class Project(Record):
    reference: str = Field(default="", pattern=r"^(?:[0-9a-f]{64}\.png)?$")
    pins: dict[str, Pin] = Field(default_factory=dict)
    kind: Literal["cad", "film"]
    title: str = Field(min_length=1, max_length=18)
    params: dict | None = None
    shots: list[Shot] = Field(default_factory=list, max_length=24)
    theme: Literal["paper", "graphite"] = "graphite"
    voice: bool = True
    heat: Literal[1, 2] | None = None

    @model_validator(mode="after")
    def validate_data(self):
        if self.kind == "cad":
            cad.validate(self.params)
            if self.pins and not self.reference:
                raise ValueError("缺少图纸")
            if any(
                k not in cad.NAMES
                or k == "unit"
                or k not in self.params
                or self.params[k] != pin.value
                for k, pin in self.pins.items()
            ):
                raise ValueError("尺寸已修改，请在图上重新定位")
            if self.shots or self.heat:
                raise ValueError("资产无需镜头或工况")
        elif self.params is not None or not self.shots or self.reference or self.pins:
            raise ValueError("讲解工程需要分镜")
        if any(s.id != f"S{i:02}" for i, s in enumerate(self.shots, 1)):
            raise ValueError("镜头编号须连续")
        if self.heat:
            if any(s.motion!="auto" for s in self.shots):
                raise ValueError("换热算例使用专用动效，请保留默认设置")
            expected = heat_shots(self.heat)
            if len(self.shots) != 4 or any(
                s.quote != t.quote or s.source != t.source
                for s, t in zip(self.shots, expected)
            ):
                raise ValueError("工况与原始记录不一致")
        return self


def heat_shots(rate):
    delta = 20 // rate
    temp = 30 + delta
    data = [
        (
            "两路流体，方向相反",
            "两股流体沿换热面反向流动，热量从热侧传向冷侧。",
            "示意图中两股流体反向流动，热量从热侧传向冷侧。",
            "逆流换热示意。两股流体反向，热量从热侧传向冷侧。",
        ),
        (
            "先固定边界条件",
            "外部调节维持换热量 20 kW，冷侧入口温度为 30 °C。",
            "外部调节维持二十千瓦的换热量，冷侧入口温度保持在三十摄氏度。",
            "稳态教学假设，外部调节维持 20 kW，冷侧入口 30 °C。",
        ),
        (
            "冷侧升温多少",
            f"冷侧热容流率为 {rate} kW/K。温升 ΔT = 20 ÷ {rate} = {delta} K。",
            f"冷侧热容流率为{'一' if rate == 1 else '二'}千瓦每开尔文，温升为{'二十' if rate == 1 else '十'}开尔文。",
            f"恒定热容流率 {rate} kW/K。ΔT = Q / C = 20 ÷ {rate} = {delta} K。",
        ),
        (
            "得到冷侧出口温度",
            f"入口加上温升，出口温度为 30 + {delta} = {temp} °C。",
            f"入口温度加上温升，得到冷侧出口温度为{'五十' if rate == 1 else '四十'}摄氏度。",
            f"由第 2、3 步推得冷侧出口 30 + {delta} = {temp} °C。仅适用于上述边界。",
        ),
    ]
    return [
        Shot(
            id=f"S{i:02}",
            title=t,
            text=x,
            narration=n,
            quote=q,
            source=f"B03 · 教学算例 / {i:02}",
            locked=i < 3,
        )
        for i, (t, x, n, q) in enumerate(data, 1)
    ]


def sample(kind):
    if kind in ("flange", "panel", "sleeve", "rail"):
        return Project(
            kind="cad",
            title={"flange":"连接法兰","panel":"仪器安装面板","sleeve":"机械轴套","rail":"多孔仪表板"}[kind],
            params=cad.defaults(kind),
        )
    if kind == "heat":
        return Project(kind="film", title="逆流换热原理", shots=heat_shots(1), heat=1)
    raise ValueError("未知示例")


def extract(title, pages):
    shots = []
    for page, text in enumerate(pages, 1):
        for n, line in enumerate(text.splitlines(), 1):
            line = line.strip().lstrip("#").strip()
            if not line:
                continue
            for chunk in re.split(r"(?<=[。！？!?])", line):
                while chunk.strip():
                    chunk = chunk.strip()
                    cut = 70 if len(chunk) > 70 else len(chunk)
                    if cut < len(chunk):
                        pivot = max(chunk.rfind(c, 0, cut) for c in "，；,、 ")
                        if pivot >= 30:
                            cut = pivot + 1
                    quote, chunk = chunk[:cut].strip(), chunk[cut:]
                    if len(shots) >= 24:
                        raise ValueError("超过 24 镜。请按章节分批导入，不会自动截断。")
                    sid = f"S{len(shots) + 1:02}"
                    shots.append(
                        Shot(
                            id=sid,
                            title=quote[:14].rstrip("。！？，,") or sid,
                            text=quote,
                            narration=quote,
                            quote=quote,
                            source=f"原文 P{page} · 行 {n}",
                        )
                    )
    if not shots:
        raise ValueError("未读到文字。扫描件请先转写并校对。")
    return Project(kind="film", title=title, shots=shots)


def validate_change(old, new):
    if old.kind != new.kind or len(old.shots) != len(new.shots) or old.heat != new.heat:
        raise ValueError("无法替换项目类型、原文或工况。请使用专用入口。")
    for a, b in zip(old.shots, new.shots):
        if (a.id, a.source, a.quote, a.origin) != (b.id, b.source, b.quote, b.origin):
            raise ValueError("原文锚点不可覆盖")
        if a.locked and a.model_copy(update={"locked": b.locked}) != b:
            raise ValueError(f"{a.id} 需要先单独解锁并保存")
    return new


def adjust(project, rate):
    if (
        not project.heat
        or type(rate) != int
        or rate not in (1, 2)
        or project.heat == rate
    ):
        raise ValueError("仅支持 B03 示例在两个不同工况间切换")
    if any(s.locked for s in project.shots[2:]):
        raise ValueError("S03 或 S04 已锁定")
    if project.shots[2:] != heat_shots(project.heat)[2:]:
        raise ValueError("关联镜头有自定义内容，请先恢复到原算例再切换，避免覆盖")
    data = project.model_dump()
    data.update(heat=rate, shots=project.shots[:2] + heat_shots(rate)[2:])
    return Project.model_validate(data)


def check(project):
    def numbers(t):
        return set(re.findall(r"[-+]?\d+(?:\.\d+)?", t))

    result = []
    if project.reference:
        result.extend(
            f"{cad.NAMES[k]} 尚未定位"
            for k in project.params
            if k in cad.NAMES and k != "unit" and k not in project.pins
        )
    for s in project.shots:
        extra = numbers(s.text + " " + s.narration + " " + s.title + " " + s.caption) - numbers(s.quote)
        actual = (s.text, s.narration)
        baseline = (s.quote, s.quote)
        if project.heat:
            ref = heat_shots(project.heat)[int(s.id[1:]) - 1]
            baseline = (ref.text, ref.narration)
        if extra:
            result.append(f"{s.id} 原文未匹配数字 {'、'.join(sorted(extra))}")
        elif actual != baseline or (s.caption and s.caption != s.narration):
            result.append(f"{s.id} 文案已改写，请核对语义和单位")
    return result
