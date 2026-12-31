"""541–550. Revisions and handoff checks. No edits or acceptance decisions."""

import base64
import binascii
import re
from collections import defaultdict

from ..production_lab.delivery_common import (
    checksum,
    code,
    codes,
    digest,
    fields,
    flag,
    integer,
    need,
    rows,
    seq,
    text,
)
from ..production_plus.ops_common import ratio, unique
from .base import Task
from .ops_table import amount, positive, table


def order_changes(d):
    old = codes(d["old"], 1, 100)
    new = codes(d["new"], 1, 100)
    # Ignore insertions/deletions for pair inversions; adjacency can still change.
    common = set(old) & set(new)
    rank = {key: i for i, key in enumerate(new)}
    out = []
    for i, key in enumerate(old):
        if key not in common:
            continue
        for key2 in old[i + 1 :]:
            if key2 in common and rank[key2] < rank[key]:
                out.append((key, key2, i + 1, rank[key] + 1))
    return table(
        "shot-inversions",
        f"{len(out)} 对镜头前后关系逆转",
        "earlier later old_position new_position",
        out,
        pairs=len(out),
        inserted=sorted(set(new) - common),
        removed=sorted(set(old) - common),
    )


def cuts(records):
    out = {}
    clock = 0
    for r in rows(records, "id first frames", "id"):
        start = amount(r["first"])
        length = positive(r["frames"])
        out[r["id"]] = (start, length, clock)
        clock += length
    return out


def notes(d):
    old = cuts(d["old"])
    new = cuts(d["new"])
    out = []
    for r in rows(d["marks"], "id shot frame", "id"):
        key = code(r["shot"])
        need(key in old, "批注引用未知旧镜头")
        first, length, _ = old[key]
        frame = integer(r["frame"], first, first + length - 1)
        pos = None
        state = "removed"
        if key in new:
            origin, count, offset = new[key]
            if origin <= frame < origin + count:
                pos = offset + frame - origin
                state = "mapped"
            else:
                state = "trimmed"
        out.append((r["id"], key, frame, pos, state))
    unlinked = sum(r[3] is None for r in out)
    return table(
        "note-conform",
        f"无法直接迁移的源帧批注 {unlinked} 条",
        "mark shot source timeline state",
        out,
        unlinked=unlinked,
        warnings=["假定同编号引用相同源媒体，时间基一致，镜头顺放、无变速及过渡。"],
    )


def artwork(d):
    def one(palette):
        return {
            r["id"]: tuple(integer(c, 0, 255) for c in seq(r["rgb"], 3, 3))
            for r in rows(palette, "id rgb", "id")
        }

    a, b = one(d["before"]), one(d["after"])
    limit = integer(d["allow"], 0, 255)
    out = []
    for key in sorted(set(a) | set(b)):
        diff = None
        if key not in a:
            state = "new"
        elif key not in b:
            state = "removed"
        else:
            diff = max(abs(x - y) for x, y in zip(a[key], b[key], strict=True))
            state = "within" if diff <= limit else "changed"
        out.append((key, diff, state))
    return table(
        "palette-changes",
        "按色板编号比对最大通道偏差和缺失项",
        "id max_difference state",
        out,
        changed=sum(x[2] == "changed" for x in out),
    )


def vocabulary(d):
    old = {r["id"]: text(r["word"]) for r in rows(d["previous"], "id word", "id")}
    changes = {}
    for r in rows(d["updates"], "id word", "id"):
        need(r["id"] in old, "未找到被替换术语")
        new = text(r["word"])
        need(old[r["id"]] != new, "术语未变化")
        changes[r["id"]] = new
    out = []
    for r in rows(d["cues"], "id body", "id", maximum=100):
        sentence = text(r["body"], 4000)
        for key, new in changes.items():
            pos = sentence.find(old[key])
            if pos >= 0:
                out.append((r["id"], key, pos, sentence.count(old[key]), old[key], new))
                need(len(out) <= 3000, "命中项过多，请拆分语料")
    return table(
        "term-recut",
        f"建议复核 {len({x[0] for x in out})} 句，不自动改写",
        "cue term first_offset count was proposed",
        out,
        hits=sum(x[3] for x in out),
        warnings=["按字面匹配，不做分词。相互包含的术语需人工甄别。"],
    )


def interchange(d):
    spec = fields(d["target"], "fps_num fps_den width height channels sample_hz")

    def normalize(s):
        a = positive(s["fps_num"])
        b = positive(s["fps_den"])
        return (
            a,
            b,
            positive(s["width"]),
            positive(s["height"]),
            positive(s["channels"]),
            positive(s["sample_hz"]),
        )

    a, b, w, h, c, f = normalize(spec)
    out = []
    for r in rows(
        d["files"], "id fps_num fps_den width height channels sample_hz", "id"
    ):
        x, y, u, v, l, k = normalize(r)
        out.append((r["id"], a * y != x * b, (w, h) != (u, v), c != l, f != k))
    n = sum(any(r[1:]) for r in out)
    return table(
        "exchange-spec",
        f"按申报参数，{n} 项需要核对转换",
        "id fps size channels sample_rate",
        out,
        mismatched=n,
        warnings=["以录入的流参数为准，未读取实际媒体文件。"],
    )


def slates(d):
    pattern = re.compile(
        r"(?P<scene>[A-Z][A-Z0-9]{0,11})_(?P<shot>[0-9]{3,5})_v(?P<version>[0-9]{3})\.(?P<ext>[a-z0-9]{2,5})"
    )
    out = []
    seen = set()
    versions = defaultdict(set)
    for name in seq(d["names"]):
        m = pattern.fullmatch(text(name, 80))
        need(m, "文件名应为大写场次_三至五位镜号_v三位版本.扩展名")
        key = (m["scene"], int(m["shot"]), m["ext"])
        version = integer(int(m["version"]), 1, 999)
        unique(seen, (*key, version))
        versions[key].add(version)
    for key, numbers in sorted(versions.items()):
        gaps = sorted(set(range(min(numbers), max(numbers) + 1)) - numbers)
        out.append(
            (*key, min(numbers), max(numbers), len(gaps), " ".join(map(str, gaps)))
        )
    return table(
        "slate-gaps",
        f"按场、镜与格式发现 {sum(r[5] for r in out)} 个中间版本缺号",
        "scene shot ext first last count gaps",
        out,
        missing=sum(r[5] for r in out),
    )


def readback(d):
    originals = {
        r["id"]: (checksum(r["sha256"]), amount(r["bytes"]))
        for r in rows(d["index"], "id sha256 bytes", "id")
    }
    received = {}
    total = 0
    for r in rows(d["received"], "id base64", "id", minimum=0):
        need(
            type(r["base64"]) is str and len(r["base64"]) <= 1400000, "接手文件超过限额"
        )
        try:
            raw = base64.b64decode(r["base64"], validate=True)
        except (ValueError, binascii.Error) as err:
            raise ValueError("接手内容应为标准 Base64") from err
        total += len(raw)
        need(total <= 1024 * 1024, "接手内容累计不超过 1 MiB")
        received[r["id"]] = (digest(raw), len(raw))
    out = []
    for key in sorted(set(originals) | set(received)):
        expected = originals.get(key)
        actual = received.get(key)
        if expected is None:
            state = "extra"
        elif actual is None:
            state = "missing"
        elif expected[1] != actual[1]:
            state = "size"
        elif expected[0] != actual[0]:
            state = "changed"
        else:
            state = "match"
        out.append(
            (key, state, actual[0] if actual else None, actual[1] if actual else None)
        )
    difference = sum(r[1] != "match" for r in out)
    return table(
        "handoff-bytes",
        f"接手文件中有 {difference} 项差异",
        "id state received_sha256 length",
        out,
        differences=difference,
        warnings=["小件逐字节回读，仅凭摘要无法证明发送身份或物理设备不同。"],
    )


def labor(d):
    out = []
    seen = set()
    for r in rows(d["attempts"], "operator task mode start finish pauses complete"):
        operator = code(r["operator"])
        task = code(r["task"])
        need(r["mode"] in ("guided", "expert"), "未知操作模式")
        unique(seen, (operator, task, r["mode"]))
        a = amount(r["start"])
        b = integer(r["finish"], a + 1, 10**8)
        last = a
        paused = 0
        for span in seq(r["pauses"], 0, 100):
            x, y = seq(span, 2, 2)
            integer(x, last, b - 1)
            integer(y, x + 1, b)
            paused += y - x
            last = y
        complete = flag(r["complete"])
        need(not complete or paused < b - a, "已完成记录操作用时不能为零")
        out.append((operator, task, r["mode"], complete, b - a, paused, b - a - paused))
    valid = [r[-1] for r in out if r[3]]
    return table(
        "operator-time",
        f"完成 {len(valid)}/{len(out)} 次，未完成不计入均值",
        "operator task mode complete elapsed pause active",
        out,
        mean_seconds=ratio(sum(valid), len(valid)),
        unfinished=len(out) - len(valid),
        warnings=["只核对录入区间。样例与自报用时不作为独立真人验收证据。"],
    )


def codecs(d):
    machines = {}
    for r in rows(d["machines"], "id decode encode", "id"):
        machines[r["id"]] = (set(codes(r["decode"], 0)), set(codes(r["encode"], 0)))
    out = []
    for r in rows(d["conversions"], "id source target", "id"):
        source = code(r["source"])
        target = code(r["target"])
        dec = {k for k, v in machines.items() if source in v[0]}
        enc = {k for k, v in machines.items() if target in v[1]}
        same = sorted(dec & enc)
        out.append((r["id"], len(dec), len(enc), " ".join(same), len(same)))
    return table(
        "codec-fit",
        "按解码与编码交集标识同机直转候选",
        "job readers writers machines count",
        out,
        singleton=sum(r[-1] == 1 for r in out),
        blocked=sum(r[-1] == 0 for r in out),
        warnings=["实际驱动、档次、位深与许可证需另验。"],
    )


def reopen(d):
    planned = {
        r["task"]: checksum(r["pin"]) for r in rows(d["tasks"], "task pin", "task")
    }
    expected = codes(d["stations"], 1, 20)
    runs = {}
    seen = set()
    for r in rows(d["events"], "id task station pin output complete", "id", minimum=0):
        k = (code(r["task"]), code(r["station"]))
        need(k[0] in planned and k[1] in expected, "复开记录不在预期范围")
        unique(seen, k)
        valid = flag(r["complete"])
        need(valid or r["output"] is None, "未完成不得填写成功摘要")
        runs[k] = (checksum(r["pin"]), checksum(r["output"]) if valid else None)
    out = []
    for task, pin in sorted(planned.items()):
        outputs = []
        counts = defaultdict(int)
        for station in expected:
            item = runs.get((task, station))
            if not item:
                counts["missing"] += 1
            elif item[0] != pin:
                counts["stale"] += 1
            elif item[1] is None:
                counts["incomplete"] += 1
            else:
                outputs.append(item[1])
        state = (
            "diverged"
            if len(set(outputs)) > 1
            else ("pending" if len(outputs) < len(expected) else "same")
        )
        out.append(
            (
                task,
                len(outputs),
                counts["missing"],
                counts["stale"],
                counts["incomplete"],
                state,
            )
        )
    return table(
        "reopen-matrix",
        "按指定输入指纹排除旧记录，再核对各环境的完成状态与差异",
        "task usable missing stale incomplete state",
        out,
        pending=sum(r[-1] != "same" for r in out),
        warnings=["工位代号不证明异机。相同输出也需要原件、人员与设备独立复核。"],
    )


def features():
    cuts_a = [
        {"id": "A", "first": 10, "frames": 40},
        {"id": "B", "first": 0, "frames": 20},
    ]
    cuts_b = [
        {"id": "B", "first": 0, "frames": 20},
        {"id": "A", "first": 20, "frames": 20},
    ]
    spec = {
        "fps_num": 25,
        "fps_den": 1,
        "width": 1920,
        "height": 1080,
        "channels": 2,
        "sample_hz": 48000,
    }
    return [
        Task(
            541,
            "剪辑顺序逆转对",
            "按稳定镜号找出先后次序交换的镜头对，新增与删除单列。",
            {
                "old": ("原镜号序列", ["A", "B", "C"]),
                "new": ("新镜号序列", ["D", "B", "A"]),
            },
            order_changes,
            "A 与 B 逆转，C 移除、D 新增。",
            "重复镜号拒绝。",
        ),
        Task(
            542,
            "源帧批注回套",
            "按镜号和源帧将旧版审片批注映射至新时间线，标出被裁与已删。",
            {
                "old": ("旧镜头起始源帧与帧数", cuts_a),
                "new": ("新镜头起始源帧与帧数", cuts_b),
                "marks": (
                    "批注镜号与源帧",
                    [
                        {"id": "M1", "shot": "A", "frame": 21},
                        {"id": "M2", "shot": "A", "frame": 11},
                    ],
                ),
            },
            notes,
            "M1 落在时间线 21 帧，M2 被裁。",
            "超出原镜头范围拒绝。",
        ),
        Task(
            543,
            "品牌色板漂移",
            "用 8 位 RGB 的最大通道偏差核对同名色板变更。",
            {
                "before": ("原色板", [{"id": "base", "rgb": [12, 100, 61]}]),
                "after": ("新色板", [{"id": "base", "rgb": [11, 105, 63]}]),
                "allow": ("通道允许差值", 3),
            },
            artwork,
            "偏差 5，超过容差。",
            "色值越界拒绝。",
        ),
        Task(
            544,
            "术语改版补录范围",
            "按旧术语逐句定位可能需要补录的旁白，保留首处位置与次数。",
            {
                "previous": ("旧词表", [{"id": "T", "word": "回水"}]),
                "updates": ("候选替代词", [{"id": "T", "word": "循环水"}]),
                "cues": (
                    "旁白编号和原文",
                    [{"id": "A", "body": "回水率取决于回水量。"}],
                ),
            },
            vocabulary,
            "A 句命中两次，只列一行。",
            "无旧词条或未变更拒绝。",
        ),
        Task(
            545,
            "媒体交换参数对照",
            "按有理帧率、分辨率、声道和采样率核对多份文件申报参数。",
            {
                "target": ("目标参数", spec),
                "files": (
                    "文件参数",
                    [
                        dict(spec, id="A", fps_num=50, fps_den=2),
                        dict(spec, id="B", channels=1),
                    ],
                ),
            },
            interchange,
            "50/2 等价 25/1，B 声道不符。",
            "分母为零拒绝。",
        ),
        Task(
            546,
            "镜号文件缺版定位",
            "按场次、镜号、格式分别找出中间版本缺号。",
            {
                "names": (
                    "已交接文件名",
                    ["PLT_001_v001.mov", "PLT_001_v003.mov", "PLT_002_v004.mov"],
                )
            },
            slates,
            "镜号 1 缺 002，镜号 2 无内部缺口。",
            "规范化镜号重复或路径名拒绝。",
        ),
        Task(
            547,
            "交接小件逐字节回读",
            "对照交接清单实际解码 Base64 数据并复核大小、内容、额外与缺失项。",
            {
                "index": (
                    "受控摘要与字节数",
                    [{"id": "A", "sha256": digest(b"ABC"), "bytes": 3}],
                ),
                "received": ("接手内容，累计 1 MiB", [{"id": "A", "base64": "QUJE"}]),
            },
            readback,
            "ABD 与 ABC 等长，内容改变。",
            "无效 Base64 拒绝。",
        ),
        Task(
            548,
            "接手计时去暂停",
            "按人、任务和模式扣除暂停区间，未完成保留但不参与均值。",
            {
                "attempts": (
                    "匿名代号、起止秒与有序暂停区间",
                    [
                        {
                            "operator": "U1",
                            "task": "T1",
                            "mode": "guided",
                            "start": 0,
                            "finish": 60,
                            "pauses": [[10, 20]],
                            "complete": True,
                        }
                    ],
                )
            },
            labor,
            "净操作 50 秒。",
            "暂停重叠或越界拒绝。",
        ),
        Task(
            549,
            "编解码同机可用性",
            "按源格式与目标格式分别检查解码和编码能力的机器交集。",
            {
                "machines": (
                    "环境代号与能力",
                    [
                        {"id": "M1", "decode": ["a"], "encode": ["b"]},
                        {"id": "M2", "decode": ["b"], "encode": ["a"]},
                    ],
                ),
                "conversions": (
                    "源、目标格式代号",
                    [{"id": "T", "source": "a", "target": "b"}],
                ),
            },
            codecs,
            "M1 单点可用。",
            "重复环境代号拒绝。",
        ),
        Task(
            550,
            "复开输入一致性矩阵",
            "按任务输入摘要与预期环境分别统计未回、过期、未完成和异样输出。",
            {
                "tasks": ("任务与输入指纹", [{"task": "T1", "pin": "a" * 64}]),
                "stations": ("预期环境代号", ["M1", "M2"]),
                "events": (
                    "环境回报，未完成输出填 null",
                    [
                        {
                            "id": "R",
                            "task": "T1",
                            "station": "M1",
                            "pin": "a" * 64,
                            "output": "b" * 64,
                            "complete": True,
                        }
                    ],
                ),
            },
            reopen,
            "T1 缺 M2，状态保持待核。",
            "重复环境回报或未知任务拒绝。",
        ),
    ]
