"""Local production jobs. No network clients, executable uploads or external paths."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

MIB = 1024**2
INPUT_LIMIT = 2 * MIB
DATA_LIMIT = 4 * MIB
FILE_LIMIT = 24 * MIB
FAMILIES = ("工业资产", "视频制作", "业务交付")
GROUPS = (
    "图纸与物料",
    "零件与制图",
    "装配与运动",
    "矿物加工",
    "电力与设备",
    "时间线精剪",
    "三维运镜",
    "图形与动效",
    "配音与字幕",
    "混音与质检",
    "指标溯源",
    "流程与数据",
    "同题评审",
    "编排与迁移",
    "交付与追溯",
)


@dataclass
class Result:
    summary: str
    data: dict
    warnings: list[str] = field(default_factory=list)
    files: dict[str, bytes] = field(default_factory=dict)


@dataclass(frozen=True)
class Feature:
    step: int
    title: str
    goal: str
    fields: dict[str, tuple[str, object]]
    run: Callable[[dict], Result]
    acceptance: str
    negative: str

    @property
    def example(self) -> dict:
        return {k: deepcopy(v) for k, (_, v) in self.fields.items()}

    @property
    def target(self) -> str:
        family, minor = divmod(self.step - 101, 50)
        return f"{12 + family}.{minor}.0"

    def describe(self):
        offset = self.step - 101
        return {
            "step": self.step,
            "target": self.target,
            "family": FAMILIES[offset // 50],
            "group": GROUPS[offset // 10],
            "title": self.title,
            "goal": self.goal,
            "fields": [
                {"key": k, "label": label, "example": value}
                for k, (label, value) in self.fields.items()
            ],
            "acceptance": self.acceptance,
            "negative": self.negative,
        }


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def encode(value, limit=DATA_LIMIT) -> bytes:
    try:
        raw = json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
    except (UnicodeError, TypeError, RecursionError, ValueError) as exc:
        raise ValueError("请检查数据层级、字符和数值范围") from exc
    if len(raw) > limit:
        raise ValueError(f"内容超过 {limit // MIB} MiB，请分批处理")
    return raw


def _object(pairs):
    item = dict(pairs)
    if len(pairs) != len(item):
        raise ValueError("同一对象出现重名字段")
    return item


def parse(raw: bytes, limit=INPUT_LIMIT):
    if len(raw) > limit:
        raise ValueError(f"输入超过 {limit // MIB} MiB")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("请输入有效 UTF-8 JSON，检查层级与分隔符") from exc


def _bound_tree(value):
    stack = [(value, 0)]
    count = 0
    while stack:
        item, depth = stack.pop()
        count += 1
        if depth > 28 or count > 100_000:
            raise ValueError("输入层级过深或节点过多")
        if isinstance(item, (dict, list)):
            if len(item) > 20_000:
                raise ValueError("单表最多 20,000 项")
            if isinstance(item, dict):
                if any(
                    type(k) is not str
                    or len(k) > 512
                    or k in ("__proto__", "constructor", "prototype")
                    for k in item
                ):
                    raise ValueError("请检查对象字段名")
                item = item.values()
            stack.extend((child, depth + 1) for child in item)
        elif type(item) is float and not math.isfinite(item):
            raise ValueError("请输入有限数值")
        elif type(item) is int and abs(item) > 2**53 - 1:
            raise ValueError("大整数超出无损范围，编号请使用文本")
        elif isinstance(item, str) and "\x00" in item:
            raise ValueError("文本不应包含空字符")


def validate(f: Feature, inputs):
    if type(inputs) is not dict or inputs.keys() != f.fields.keys():
        raise ValueError("字段与当前工具不一致，请从样例重新填写")
    _bound_tree(inputs)
    for key, (label, example) in f.fields.items():
        kind = type(example)
        if type(inputs[key]) not in ((int, float) if kind in (int, float) else (kind,)):
            raise ValueError(f"{label} 类型与样例不符")
    return sha(encode(inputs, INPUT_LIMIT))


def checked_files(files):
    if type(files) is not dict or len(files) > 100:
        raise ValueError("附件清单不合法")
    used = {"manifest.json", "result.json", "input.json"}
    size = 0
    items = []
    for name, raw in files.items():
        if (
            not re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9_.-]{0,96}\.[A-Za-z0-9]{1,12}", name
            )
            or name.lower() in used
            or ".." in name
            or name.rsplit(".", 1)[1].lower()
            in {
                "exe",
                "bat",
                "cmd",
                "ps1",
                "com",
                "dmg",
                "sh",
                "js",
                "py",
                "app",
                "command",
                "lnk",
            }
        ):
            raise ValueError("不支持的附件名或重名文件")
        used.add(name.lower())
        if not isinstance(raw, bytes) or not raw:
            raise ValueError("附件为空或格式有误")
        size += len(raw)
        if size > FILE_LIMIT:
            raise ValueError("附件总量不能超过 24 MiB")
        items.append({"name": name, "size": len(raw), "sha256": sha(raw)})
    return items


def execute(f: Feature, inputs) -> tuple[dict, dict[str, bytes]]:
    source = validate(f, inputs)
    try:
        result = f.run(deepcopy(inputs))
    except (
        ArithmeticError,
        KeyError,
        IndexError,
        TypeError,
        RecursionError,
        UnicodeError,
    ) as exc:
        raise ValueError("请核对明细字段、数量与数值范围") from exc
    if (
        not isinstance(result, Result)
        or not isinstance(result.summary, str)
        or not result.summary.strip()
        or not isinstance(result.data, dict)
        or not isinstance(result.warnings, list)
        or any(not isinstance(w, str) for w in result.warnings)
    ):
        raise ValueError("工具返回数据不完整")
    payload = {
        "step": f.step,
        "title": f.title,
        "target": f.target,
        "catalog": revision(),
        "input_sha256": source,
        "summary": result.summary,
        "data": result.data,
        "warnings": result.warnings,
        "files": checked_files(result.files),
        "independent_acceptance": False,
        "published": False,
        "scope": "local",
    }
    raw = encode(payload)
    return {**payload, "result_sha256": sha(raw)}, result.files


@lru_cache(maxsize=1)
def registry():
    from . import delivery, industry, post

    items = [*industry.features(), *post.features(), *delivery.features()]
    ordered = sorted(items, key=lambda f: f.step)
    if [f.step for f in ordered] != list(range(101, 251)) or len(
        {f.title for f in items}
    ) != 150:
        raise RuntimeError("制作实验室目录缺失或重复")
    for f in ordered:
        if not (
            f.fields
            and f.title
            and f.goal
            and f.acceptance
            and f.negative
            and callable(f.run)
        ):
            raise RuntimeError(f"制作实验室条目不完整 {f.step}")
        validate(f, f.example)
    return {f.step: f for f in ordered}


@lru_cache(maxsize=1)
def revision():
    # Scope this identifier to the lab implementation and its field contracts.
    # It is distinct from a build ID or a release signature.
    root = Path(__file__).parent
    files = {p.name: sha(p.read_bytes()) for p in sorted(root.glob("*.py"))}
    return sha(encode([files, [f.describe() for f in registry().values()]], 12 * MIB))


def feature(step):
    if type(step) is not int or step not in registry():
        raise ValueError("未安装此制作任务")
    return registry()[step]
