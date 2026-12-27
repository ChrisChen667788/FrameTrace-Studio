"""Purchasing lessons, time mapping and native-media review. No trading or I/O."""

import hashlib
from collections import Counter
from fractions import Fraction
from math import ceil

from .cases_core import (
    action,
    amount,
    boolean,
    codes,
    decimal,
    enum,
    integer,
    items,
    need,
    ratio,
    rows,
    sha,
    text,
    token,
)


def origins(d):
    labels = {"measured": "实测", "replay": "交易回放", "assumed": "教学假设"}
    evidence = rows(d["sources"])
    groups = {}
    counts = Counter()
    for key, record in rows(d["claims"]).items():
        source_id = token(record["source"])
        src = evidence[source_id]
        owner = token(src["subject"])
        kind = enum(src["kind"], labels)
        need(
            owner == record["subject"] and kind == record["kind"],
            "来源主体或证据类别与表述不符",
        )
        groups.setdefault(owner, []).append(
            {
                "id": key,
                "source": source_id,
                "anchor": text(src["anchor"]),
                "caption": f"【{labels[kind]} · {owner}】{text(record['claim'])}",
            }
        )
        counts[kind] += 1
    return {
        "subjects": groups,
        "counts": dict(counts),
        "warning": "多主体同屏须分列，禁止合并归属" if len(groups) > 1 else "",
    }


def balance(d):
    enum(d["unit"], ("MWh",))
    load, locked = amount(d["load"]), amount(d["locked"])
    if enum(d["basis"], ("net", "gross")) == "gross":
        own = amount(d["self_used"])
        need(own <= load, "自发自用量超过总用电")
        load -= own
    else:
        need("self_used" not in d, "净用电已扣自发自用，请移除重复扣减项")
    need(locked <= load, "已锁定量超过净用电量")
    return {
        "unit": "MWh",
        "net": decimal(load),
        "locked": decimal(locked),
        "exposure": decimal(load - locked),
    }


def stress(d):
    enum(d["unit"], ("CNY/MWh",))
    budget, step, exposed, base = map(
        amount, (d["budget_cny"], d["step_mwh"], d["exposure"], d["forecast"])
    )
    need(step > 0, "可交易增量必须为正")
    results = []
    for label, row in rows(d["scenarios"]).items():
        delta = amount(row["price"]) - base
        need(delta > 0, "压力价须高于基准价")
        allowed = (budget // (step * delta)) * step
        results.append(
            {
                "id": label,
                "delta_cny_per_mwh": decimal(delta),
                "max_open_mwh": decimal(allowed),
                "gap_mwh": decimal(max(0, exposed - allowed)),
                "extra_cny": decimal(delta * exposed),
                "over_budget_cny": decimal(max(0, delta * exposed - budget)),
            }
        )
    return {"assumed": True, "scenarios": results}


def story(d):
    key = token(d["order"])
    exposed, plan, filled = map(amount, (d["exposure"], d["plan"], d["filled"]))
    need(0 <= filled <= plan <= exposed and plan > 0, "请检查敞口、计划与模拟成交量")
    price = d["price"]
    need(bool(filled) == (price is not None), "模拟有成交才需填写成交均价")
    phrases = [
        f"还有 {decimal(exposed)} 兆瓦时没锁定价格。",
        f"这笔计划买 {decimal(plan)} 兆瓦时。",
    ]
    if filled:
        cost = amount(price) * filled
        phrases.append(f"模拟成交 {decimal(filled)} 兆瓦时，对应 {decimal(cost)} 元。")
    else:
        phrases.append("本次模拟没有成交。")
    phrases.extend(
        [
            f"计划里还有 {decimal(plan - filled)} 兆瓦时未成交。",
            f"从原来的敞口扣掉成交量，还剩 {decimal(exposed - filled)} 兆瓦时。",
        ]
    )
    frames = integer(d["frames"], 1)
    fps = ratio(d["fps"])
    # Five visible characters per second is a draft reading estimate only.
    required = [ceil(len(p) * fps / 5) for p in phrases]
    minimum = sum(required)
    need(frames >= minimum, f"请为草稿预留至少 {minimum} 帧")
    cuts = []
    start = acc = 0
    for p, span in zip(phrases, required):
        acc += span
        end = frames * acc // minimum
        cuts.append({"order": key, "start": start, "end": end, "line": p})
        start = end
    return {
        "unfilled": decimal(plan - filled),
        "remaining": decimal(exposed - filled),
        "cuts": cuts,
    }


def fanout(d):
    graph = rows(d["nodes"])
    changed = set(codes(d["changed"]))
    need(changed <= graph.keys(), "未找到变更节点")
    status = {}
    order = []
    visiting = set()

    def visit(key):
        if key in status:
            return status[key]
        need(key not in visiting and key in graph, "引用缺失或形成循环")
        visiting.add(key)
        node = graph[key]
        parents = codes(node["parents"], empty=True)
        dependencies = [visit(parent) for parent in parents]
        locked = boolean(node.get("locked", False))
        state = "keep"
        if any(s in ("blocked", "locked") for s in dependencies):
            state = "blocked"
        elif key in changed or "rebuild" in dependencies:
            state = "locked" if locked else "rebuild"
        visiting.remove(key)
        status[key] = state
        order.append(
            {
                "id": key,
                "layer": token(node["layer"]),
                "state": state,
                "causes": [p for p in parents if status[p] != "keep"],
            }
        )
        return state

    for key in graph:
        visit(key)
    return {
        "ok": not {"blocked", "locked"}.intersection(status.values()),
        "order": order,
    }


def _timestamp(ms):
    seconds, ms = divmod(ms, 1000)
    minutes, s = divmod(seconds, 60)
    h, m = divmod(minutes, 60)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def retime(d):
    fps = ratio(d["fps"])
    rate = integer(d["rate"], 1, 384000)
    out = []
    offsets = []
    frames = 0
    for key, chapter in rows(d["chapters"]).items():
        samples = integer(chapter["samples"], 1)
        size = ceil(samples * fps / rate)
        offsets.append({"id": key, "start": frames, "frames": size})
        origin = frames / fps
        prev = 0
        for cue in items(chapter["cues"]):
            a, b = integer(cue["start"]), integer(cue["end"])
            need(prev <= a < b <= samples, "字幕重叠、倒置或跨越章末")
            prev = b
            start, end = [round((origin + Fraction(t, rate)) * 1000) for t in (a, b)]
            line = text(cue["line"], 500)
            need(end > start and "-->" not in line, "字幕过短或含非法时间标记")
            out.append(
                f"{len(out) + 1}\n{_timestamp(start)} --> {_timestamp(end)}\n{line}\n"
            )
        frames += size
    return {"chapters": offsets, "frames": frames, "srt": "\n".join(out)}


def _track(t):
    tb = ratio(t["timebase"])
    errors = []
    last = None
    for index, packet in enumerate(items(t["packets"], 100000)):
        start = integer(packet["pts"], -(10**12))
        if (last is None and start > 0) or (last is not None and start != last):
            errors.append(index)
        last = start + integer(packet["duration"], 1)
    return tb * last, errors


def sync(d):
    video, video_gaps = _track(d["video"])
    audio, audio_gaps = _track(d["audio"])
    need(min(video, audio) > 0, "尾点须晚于零点")
    same = sha(d["original_pcm"]) == sha(d["joined_pcm"])
    padding = integer(d["decoded_samples"]) - audio * integer(d["rate"], 1, 384000)
    return {
        "ok": same
        and video == audio
        and not video_gaps
        and not audio_gaps
        and padding >= 0,
        "video_end_ms": decimal(video * 1000),
        "audio_end_ms": decimal(audio * 1000),
        "audio_minus_video_ms": decimal((audio - video) * 1000),
        "container_ms": decimal(amount(d["container_ms"])),
        "decoded_tail_samples": decimal(padding),
        "video_discontinuities": video_gaps,
        "audio_discontinuities": audio_gaps,
        "pcm_identical": same,
    }


def _ranges(other, frames, empty=False):
    result = []
    for pair in items(other, empty=empty):
        need(type(pair) is list and len(pair) == 2, "每个区间须包含起止帧")
        a, b = map(integer, pair)
        need(a < b <= frames, "区间为空或越界")
        result.append((a, b))
    merged = []
    for a, b in sorted(result):
        if merged and merged[-1][1] >= a:
            merged[-1][1] = max(b, merged[-1][1])
        else:
            merged.append([a, b])
    return merged


def patch(d):
    n = integer(d["frames"], 1)
    rate = integer(d["rate"], 1, 384000)
    fps = ratio(d["fps"])
    edits = _ranges(d["edits"], n)
    locks = _ranges(d["locks"], n, empty=True)
    need(all(b <= c or a >= e for a, b in edits for c, e in locks), "改稿与锁定区相交")
    need(fps <= rate, "每帧不足一个音频样点")
    segments = []

    def add(start, end, mode):
        if start < end:
            segments.append(
                {
                    "mode": mode,
                    "frames": [start, end],
                    "samples": [round(f * rate / fps) for f in (start, end)],
                }
            )

    cursor = 0
    for a, b in edits:
        add(cursor, a, "keep")
        add(a, b, "replace")
        cursor = b
    add(cursor, n, "keep")
    return {"edits": edits, "segments": segments}


def compare(d):
    keys = ["source", "patch", "cold"]
    streams = [items(d[k], 50000) for k in keys]
    n = len(streams[0])
    need(all(len(stream) == n for stream in streams), "三路帧数不一致")
    first_frame = integer(d.get("first_frame", 0))
    mask = bytearray(n)
    for a, b in _ranges(d["edits"], n, empty=True):
        mask[a:b] = b"\x01" * (b - a)
    manifests = {
        k: hashlib.sha256(b"".join(bytes.fromhex(sha(h)) for h in stream)).hexdigest()
        for k, stream in zip(keys, streams)
    }
    differences = {"missed": [], "outside": [], "cold": []}
    changed = 0
    for i, (original, edit, rebuilt) in enumerate(zip(*streams)):
        if mask[i]:
            if original == edit:
                differences["missed"].append(first_frame + i)
            else:
                changed += 1
        elif original != edit:
            differences["outside"].append(first_frame + i)
        if edit != rebuilt:
            differences["cold"].append(first_frame + i)
    first = min((v[0] for v in differences.values() if v), default=None)
    return {
        "ok": first is None,
        "frame_range": [first_frame, first_frame + n],
        "manifests": manifests,
        "changed": changed,
        "first_bad": first,
        "counts": {k: len(v) for k, v in differences.items()},
        "examples": {k: v[:20] for k, v in differences.items()},
    }


def handoff(d):
    scope = token(d["use"])
    roles = {
        "player",
        "captions",
        "voice",
        "calculation",
        "license",
        "manifest",
        "movie",
    }

    def index(entries):
        result = {}
        for item in items(entries):
            path = text(item["path"])
            segments = path.split("/")
            identity = "/".join(token(k).casefold() for k in segments)
            need(identity not in result, "存在重复文件")
            result[identity] = (enum(item["role"], roles), sha(item["sha"]), path)
        return result

    expected, actual = index(d["expected"]), index(d["actual"])
    missing_roles = roles - {v[0] for v in expected.values()}
    issues = {
        "missing_roles": sorted(missing_roles),
        "missing": sorted(expected.keys() - actual.keys()),
        "extra": sorted(actual.keys() - expected.keys()),
        "drift": sorted(
            k for k, v in expected.items() if k in actual and actual[k] != v
        ),
        "unauthorized": scope not in codes(d["licensed"], empty=True),
        "renamed": text(d["title"]) != text(d["player_title"]),
    }
    return dict(ok=not any(issues.values()), **issues)


_FILES = [
    {"path": f"lesson/{k}.dat", "role": k, "sha": str(i) * 64}
    for i, k in enumerate(
        ("player", "captions", "voice", "calculation", "license", "manifest", "movie")
    )
]
ACTIONS = {
    "power_origins": action(
        "区分实测与教学假设",
        "按主体给每条字幕绑定证据和出处。",
        origins,
        {
            "sources": [
                {
                    "id": "A",
                    "subject": "园区甲",
                    "kind": "measured",
                    "anchor": "负荷表-行2",
                },
                {"id": "B", "subject": "课堂", "kind": "assumed", "anchor": "算例-图1"},
            ],
            "claims": [
                {
                    "id": "K1",
                    "subject": "园区甲",
                    "source": "A",
                    "kind": "measured",
                    "claim": "负荷曲线",
                },
                {
                    "id": "K2",
                    "subject": "课堂",
                    "source": "B",
                    "kind": "assumed",
                    "claim": "压力情景",
                },
            ],
        },
        "来源 主体 发电工况 实测 回放 教学假设 证据分级",
        "n057 n067",
    ),
    "power_balance": action(
        "净用电与锁定量复算",
        "输入净量或总量和自发自用量，复算购电敞口。",
        balance,
        {"unit": "MWh", "basis": "net", "load": "95.5", "locked": "44.25"},
        "净用电 电量平衡 光伏重复扣减 敞口 已锁定量 购电",
        "n050",
    ),
    "power_stress": action(
        "压力情景与风险预算",
        "按元每兆瓦时测算教学情景下可承受量与缺口。",
        stress,
        {
            "unit": "CNY/MWh",
            "budget_cny": 900,
            "forecast": 300,
            "step_mwh": "0.5",
            "exposure": "51.25",
            "scenarios": [{"id": "中", "price": 320}, {"id": "高", "price": 365}],
        },
        "风险预算 压力测试 压力价 价差 可承受量",
        "n050",
    ),
    "power_story": action(
        "用一笔订单讲清余量",
        "生成模拟成交、未成交与敞口的分镜草稿。",
        story,
        {
            "order": "SIM-01",
            "exposure": "51.25",
            "plan": 40,
            "filled": 30,
            "price": 320,
            "frames": 900,
            "fps": 30,
        },
        "单笔订单 未成交 成交均价 模拟成交 剩余量 新手讲解",
        "n057 n060",
    ),
    "power_fanout": action(
        "改值后逐镜排查影响",
        "沿依赖关系回溯量价、旁白、字幕、交互和渲染任务。",
        fanout,
        {
            "changed": ["price"],
            "nodes": [
                {"id": "price", "layer": "输入", "parents": []},
                {"id": "sheet", "layer": "复算", "parents": ["price"]},
                {"id": "line", "layer": "旁白", "parents": ["sheet"]},
                {"id": "S2", "layer": "镜头", "parents": ["sheet", "line"]},
            ],
        },
        "改稿传播 依赖关系 量价联动 交互默认值 锁定 重渲染",
        "x404 n061",
    ),
    "power_retime": action(
        "章节字幕合版校时",
        "按独立补帧后的章节起点生成全片 SRT。",
        retime,
        {
            "fps": "30000/1001",
            "rate": 48000,
            "chapters": [
                {
                    "id": k,
                    "samples": 48000,
                    "cues": [{"start": 0, "end": 47000, "line": "核对本章电量"}],
                }
                for k in ("C1", "C2")
            ],
        },
        "分章配音 章内字幕 章节时间线 字幕重定时 样点 合版 SRT",
        "v414 n069",
    ),
    "power_sync": action(
        "音轨包尾与拼接核对",
        "按显示顺序核对原声摘要、包尾、断点与解码补样。",
        sync,
        {
            "rate": 48000,
            "container_ms": 1000,
            "decoded_samples": 48128,
            "original_pcm": "a" * 64,
            "joined_pcm": "a" * 64,
            "video": {"timebase": "1/30", "packets": [{"pts": 0, "duration": 30}]},
            "audio": {
                "timebase": "1/48000",
                "packets": [
                    {"pts": -128, "duration": 128},
                    {"pts": 0, "duration": 48000},
                ],
            },
        },
        "音画同步 包尾 尾垫 音频拼接 容器时长 音轨 PCM",
        "n065 x406",
    ),
    "power_patch": action(
        "局改帧段与锁区核对",
        "计算半开帧段及等时音频样点边界。",
        patch,
        {
            "rate": 48000,
            "fps": 30,
            "frames": 240,
            "edits": [[42, 60], [60, 75]],
            "locks": [[0, 30]],
        },
        "局部改稿 局改 锁定区间 保护段 决定表 帧区间",
        "n061 n062",
    ),
    "power_compare": action(
        "原画质局改三路复验",
        "输入同规格全分辨率逐帧摘要，检查越界、漏改和冷重建差异。",
        compare,
        {
            "source": ["a" * 64] * 3,
            "patch": ["a" * 64, "b" * 64, "a" * 64],
            "cold": ["a" * 64, "b" * 64, "a" * 64],
            "edits": [[1, 2]],
        },
        "逐帧比对 原分辨率 原画质 冷重建 逐帧摘要 画面漂移",
        "n064 x403",
    ),
    "power_handoff": action(
        "课程离线交接核对",
        "比对播放器标题、许可范围与文件清单。",
        handoff,
        {
            "use": "内训",
            "licensed": ["内训"],
            "title": "园区购电课堂",
            "player_title": "园区购电课堂",
            "expected": _FILES,
            "actual": [dict(x) for x in _FILES],
        },
        "课程转用 离线播放器 许可范围 交接清单 引证",
        "n070 v419",
    ),
}
