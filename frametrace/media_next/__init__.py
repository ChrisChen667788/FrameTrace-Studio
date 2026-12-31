"""Bounded, offline production tools for roadmap 61–70."""

import json
import sqlite3
import struct
import wave

from PIL import Image

from .audio import align, dialogue, master
from .build import increment
from .examples import examples
from .pilot import pilot
from .source import kit
from .visual import camera, grade_return, inspect_frames, layers

__all__ = ["examples", "run"]
OPS = {
    61: (camera, "屏幕投影曲线及指定落幅观测，未自动跟踪实拍主体"),
    62: (layers, "已提交的三家候选、评分、任务和成本声明，未发单或核实许可原件"),
    63: (dialogue, "逐句 PCM 与字幕复核，未核实权属或听审"),
    64: (align, "已给定的词与音素采样点，未运行识别器"),
    65: (pilot, "本地 SQLite 代理试算，节点条件与掉线为注入，未联网或结算"),
    66: (grade_return, "提交的技术约束与 RGB8 色卡，未测真实 HDR 显示链"),
    67: (increment, "本地分层配方缓存，权限按所给快照演练，未调用外部渲染器"),
    68: (inspect_frames, "逐张核对提供的 PNG 和固定矩形锁区，未验证原母带帧序"),
    69: (master, "本机解码 MOV/MP4 单视频及至多一条音轨，不含独立配乐听审"),
    70: (kit, "离线封面复建，未执行原生工程、核验外部权属或异机接手"),
}


def run(n: int, data: dict) -> dict:
    if type(n) is not int or n not in OPS or type(data) is not dict:
        raise ValueError("未知媒体操作")
    try:
        if (
            len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode())
            > 32_000_000
        ):
            raise ValueError("请拆分后复核")
        fn, scope = OPS[n]
        output = fn(data)
        state = (
            "blocked"
            if output["issues"]
            else ("draft" if output.get("active") == "draft" else "review")
        )
        return dict(output, state=state, scope=scope, independent_acceptance=False)
    except (
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        ArithmeticError,
        EOFError,
        struct.error,
        wave.Error,
        RecursionError,
        Image.DecompressionBombError,
        OSError,
        sqlite3.Error,
    ) as exc:
        raise ValueError("请核对输入字段、文件或本机媒体工具") from exc
