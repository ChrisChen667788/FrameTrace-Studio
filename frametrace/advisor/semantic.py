"""Optional local retrieval. Suggestions carry no permission to execute an action."""

import atexit
import json
import math
import os
import re
import subprocess
import sys
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from time import monotonic

from .catalog import registry, validate_object
from .concepts import PATTERNS

_REVISION = "b5d9f5c027e87b6f0b6fa4b614f8f9cdc45ce0e8"
_COLD_TIMEOUT = 50.0
_QUERY_TIMEOUT = 5.0
_LOCK = Lock()
_process = None
_key = None
_failed = None
_retry_at = 0.0


# Describe each purpose in the vocabulary of a requester, alongside the
# literal tool names and contract hints. These are index text only.
_INTENT = {
    "bank_anchor": "检查手册识别结果，把引用的条文定位到原文页码、行号或框选位置",
    "bank_day": "业务遇到日切、节假日或调休，确定该记在哪个工作日",
    "bank_late": "客服已切换到别的业务，拦截过期的推荐和迟到的弹窗提醒",
    "bank_leaks": "检查交给学生的试卷包有没有不小心暴露答案或敏感内容",
    "bank_quiz": "给老师和学生分别出题卷，讲师才拿到标准答案和解析",
    "bank_reopen": "验收教学资料交接，重新打开师生两套题包，逐道检查题号和答案归属",
    "bank_replay": "还原客服在某个时间能看到的工单状态，不能提前展示尚未收到的回执",
    "bank_resolve": "同一客户有多笔账单分期，弄清他具体在问哪笔，要办其中一期还是全部",
    "bank_retries": "模拟用户连点或并发重试，避免同一笔活动重复报名或受理",
    "bank_rules": "新旧制度交替，按人员岗位和审批生效日期确认应该执行哪版规定",
    "film_anchor": "解说念到某个字时画面动作应落在哪一帧，找出音画错位的词",
    "film_boundary": "追踪数据有没有上传云端，确认所谓纯本地处理是否有依据",
    "film_budget": "试跑后估算一批视频要渲染多久，机器显存和硬盘空间能否撑住",
    "film_checkpoints": "把不同训练步数记录的损失值做成随时间展开的曲线动画",
    "film_citations": "回答引用的资料是否真的支持结论，区分搜到资料和引用正确",
    "film_compare": "把两个模型对同一问题的回答匿名配对，核对人评投票是否公平可比",
    "film_delivery": "检查最终视频的分辨率、格式、时长以及音视频参数是否符合交付要求",
    "film_dubbing": "中英文字幕统一时间轴，给配音稿标注专有名词读法和说不完的句子",
    "film_handoff": "接手产品宣传片项目，清点源文件、版本和声音画面审阅记录",
    "film_invariants": "检查美化画面有没有改掉原始技术图里的连接关系、数字、权限和操作顺序",
    "film_redo": "只重做素材变动牵连的部分，遇到锁定的内容先报告冲突",
    "film_scores": "用色块图展示逐题评分的对错、漏评与重复打分一致性",
    "film_seek": "来回拖动播放头，同一时间能否重现同一画面，排查空白或冻结",
    "film_shortlist": "根据观众是谁挑选值得讲的产品卖点，区分已证明的能力和未来目标",
    "film_shots": "多个镜头中同一个物体的颜色、状态和箭头方向要连贯，按顺序出现",
    "film_sources": "大屏宣传数字要能查到测试来源，标明是实测数据、旧值还是目标",
    "film_storyboard": "规划宣传片各个镜头讲什么、占多少秒，预留开场和收尾的品牌展示",
    "film_throughput": "统计模型响应快慢，分别计算首字等待、整段生成耗时和每秒输出速度",
    "film_trace": "还原智能助手每次调用工具的先后顺序，核对授权、失败重试与执行结果",
    "film_typography": "同一组数字和标题分别适配手机竖屏与电脑横屏，做两版可编辑图卡",
    "plant_archive": "三维工程拷到另一台断网机器前，清点所有外部链接、材质和纹理图片",
    "plant_belt": "矿石经过多段输送带和中转点，算上停留要多久才能运到料仓",
    "plant_circuit": "检查选矿流程能否走通，返回的物料有没有通路绕回原来的设备",
    "plant_clearance": "两个运动部件中途是否发生碰撞、穿模，找出最小间隙及发生时间",
    "plant_coverage": "旁白讲到关键零件时画面中能不能看清，标出被挡住或没拍到的时段",
    "plant_datum": "模型导出后位置或左右方向不对，用对应坐标点判断是整体移动还是翻转",
    "plant_disc": "追踪圆盘过滤机一块扇板如何吸附、吹脱和刮下滤饼，检查动作先后",
    "plant_drive": "电机带动多级齿轮和皮带轮，算每根轴转多快、往哪边转",
    "plant_evidence": "区分设备实物、内部构造和运行情况，有哪些只是参考图推测",
    "plant_photos": "现场照片名称编号相同但拍的东西不同，按实际内容查重复与冲突",
    "plant_reuse": "生成新模型之前先查资产库存和历史订单，避免重复建模和重复付费",
    "plant_review": "零件交给工厂加工前核对图纸尺寸、公差、测量记录与人工复核条件",
    "plant_sampling": "轮子或叶片明明在转，拍出来却像倒转或不动，判断抽帧频闪问题",
    "plant_scale": "实物尺寸与模型大小不符，判断单位换算错误还是某个方向拉伸变形",
    "plant_screen": "按颗粒大小判断矿石能否穿过筛网，分别统计粗细料的重量",
    "plant_section": "把三维零件沿指定平面剖开，得到截面上首尾相接的轮廓线",
    "plant_slurry": "分别核算进出矿浆中的干矿量与水量，检查浓度和物料守恒",
    "plant_trace": "让一颗矿粒沿拐弯路线匀速移动，按实际路程安排关键帧",
    "plant_views": "外部和剖视两个角度拍到的是否是同一个部件，动作和转角有没有同步",
    "plant_winding": "修复三维模型表面法线朝反的问题，保持所有顶点坐标不动",
    "power_balance": "用电需求扣除自产自用和已签电量后，还剩多少电需要购买",
    "power_compare": "对比改前、局部更新和整片重新渲染的高清画面，排查误改漏改",
    "power_fanout": "电量电价数字更新后，哪些讲解、字幕、交互和镜头要一起调整",
    "power_handoff": "课程发给客户离线播放前，核对课件目录、授权和播放器显示的名称",
    "power_origins": "逐句确认电力课件说的是哪家企业，哪些是实际数据，哪些是举例假设",
    "power_patch": "只替换指定一小段画面与声音，算准起止点，避开禁止修改的区域",
    "power_retime": "多个章节拼成完整课程，按每段补齐后的时长平移字幕时间码",
    "power_story": "用下单买电、部分成交和剩余未买到的过程设计教学动画",
    "power_stress": "模拟电价波动造成的损失，估算给定风险限额下还能承受多少未锁电量",
    "power_sync": "几段录音接起来多出一截，核对原声音频接缝、尾部和解码补样",
}


def _model_dir():
    override = os.getenv("FT_ADVISOR_EMBED_DIR")
    if override:
        return Path(override).expanduser().absolute()
    home = Path(os.getenv("HF_HOME", Path.home() / ".cache" / "huggingface"))
    hub = Path(os.getenv("HF_HUB_CACHE", home / "hub"))
    return (
        (hub / "models--BAAI--bge-large-zh" / "snapshots" / _REVISION)
        .expanduser()
        .absolute()
    )


def _worker_command(python, model):
    # No forwarded cloud credentials, no shell, no task in argv.
    env = {
        k: os.environ[k]
        for k in (
            "HOME",
            "TMPDIR",
            "TEMP",
            "TMP",
            "SYSTEMROOT",
            "PATH",
            "LANG",
            "LC_ALL",
        )
        if k in os.environ
    }
    env.update(
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        DO_NOT_TRACK="1",
        TOKENIZERS_PARALLELISM="false",
    )
    worker = Path(__file__).with_name("semantic_worker.py")
    return [python, "-I", "-B", "-u", str(worker), str(model)], env


def _start(python, model):
    command, env = _worker_command(python, model)
    return subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        close_fds=True,
    )


def _stop():
    global _process, _key
    proc, _process, _key = _process, None, None
    if proc is not None:
        try:
            proc.kill()
            proc.wait(timeout=0.5)
        except (OSError, subprocess.TimeoutExpired):
            return
        for stream in (proc.stdin, proc.stdout):
            try:
                stream.close()
            except OSError:
                pass


atexit.register(_stop)


def _exchange(proc, payload, timeout):
    # Include both a potentially blocked input write during cold start and response read.
    response = Queue(1)

    def communicate():
        try:
            proc.stdin.write(payload)
            proc.stdin.flush()
            response.put(proc.stdout.readline(4096))
        except (OSError, ValueError):
            response.put(b"")

    if timeout <= 0:
        raise TimeoutError
    thread = Thread(target=communicate, daemon=True)
    thread.start()
    try:
        raw = response.get(timeout=timeout)
    except Empty as exc:
        raise TimeoutError from exc
    if not raw.endswith(b"\n"):
        raise ValueError("incomplete response")
    return json.loads(raw)


def _compact(text):
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def _grams(text):
    return {
        word[i : i + 2]
        for word in re.findall(r"[a-z0-9]+|[一-龥]+", text)
        for i in range(len(word) - 1)
    }


@lru_cache(maxsize=1)
def _lexicon(ids, docs):
    # Terms from the shipped action descriptions only. Common verbs and nouns
    # offer less evidence than vocabulary specific to one family of actions.
    words = [_grams(_compact(doc)) for doc in docs]
    freq = Counter(w for row in words for w in row)
    return tuple(
        (PATTERNS.get(key, ()), {w: 1 / math.sqrt(freq[w]) for w in row})
        for key, row in zip(ids, words, strict=True)
    )


def _evidence(task, ids, docs):
    query = _compact(task)
    terms = _grams(query)
    evidence = []
    for patterns, weights in _lexicon(ids, docs):
        spans = [[(m.start(), m.end()) for m in p.finditer(query)] for p in patterns]
        paired = len(spans) == 2 and any(
            b <= c or d <= a for a, b in spans[0] for c, d in spans[1]
        )
        support = sum(
            min(1.0, max((b - a for a, b in matches), default=0) / 2)
            for matches in spans
        )
        lexical = math.fsum(weights[t] for t in terms.intersection(weights))
        evidence.append(
            round(
                (0.071 if paired else 0) + 0.017 * support + 0.012 * min(4, lexical), 6
            )
        )
    return evidence


def _decode(rows, ids, evidence=None):
    if type(rows) != list or len(rows) != min(len(ids), 4):
        raise ValueError("bad result count")
    answer = []
    seen = set()
    for row in rows:
        if type(row) != list or len(row) != 2:
            raise ValueError("bad result")
        i, score = row
        if (
            type(i) != int
            or not 0 <= i < len(ids)
            or i in seen
            or type(score) not in (float, int)
            or not math.isfinite(score)
            or not -1 <= score <= 1
        ):
            raise ValueError("invalid suggestion")
        seen.add(i)
        answer.append({"id": ids[i], "similarity": float(score)})
    prior = dict(zip(ids, evidence, strict=True)) if evidence else {}
    # Preserve the actual embedding cosine. The lexical bonus affects order
    # only and grants no permission to dispatch any action.
    return sorted(
        answer, key=lambda x: (-x["similarity"] - prior.get(x["id"], 0), x["id"])
    )


def index_documents():
    """Use the same reviewed descriptions for direct and prebuilt indexes."""
    items = sorted(registry().items())
    ids = tuple(k for k, _ in items)
    docs = tuple(
        "。".join(
            (
                _INTENT.get(k, a["title"]),
                a["title"],
                a["hint"],
                "、".join(a["tags"]),
            )
        )
        for k, a in items
    )
    return ids, docs


def suggest(task: str) -> list[dict]:
    """Use a shared, serialized CPU index when explicitly enabled. Fail closed."""
    global _process, _key, _failed, _retry_at
    if os.getenv("FT_ADVISOR_EMBED") != "1":
        return []
    if type(task) != str or not 0 < len(task.strip()) <= 700 or len(task) > 1400:
        return []
    try:
        validate_object({"task": task})
        model = _model_dir()
        if not all(
            (model / name).is_file()
            for name in ("config.json", "tokenizer.json", "model.safetensors")
        ):
            return []
        python = os.getenv("FT_ADVISOR_EMBED_PYTHON") or sys.executable
        ids, docs = index_documents()
        source = os.getenv("FT_ADVISOR_EMBED_INDEX", "")
        expected = os.getenv("FT_ADVISOR_EMBED_DIGEST", "")
        if source or expected:
            file = Path(source)
            if (
                not file.is_absolute()
                or file.is_symlink()
                or not file.is_file()
                or not re.fullmatch("[0-9a-f]{64}", expected)
            ):
                return []
        current = python, model, ids, docs, source, expected
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        return []
    deadline = monotonic() + _COLD_TIMEOUT
    if not _LOCK.acquire(timeout=_COLD_TIMEOUT):
        return []
    try:
        if current == _failed and monotonic() < _retry_at:
            return []
        cold = _key != current or _process is None or _process.poll() is not None
        evidence = _evidence(task, ids, docs)
        message = {"task": task, "evidence": evidence}
        if cold:
            _stop()
            _process = _start(python, model)
            _key = current
            message["documents"] = docs
            if source:
                message["index"] = [source, expected]
        payload = json.dumps(message, ensure_ascii=False).encode() + b"\n"
        remaining = deadline - monotonic()
        result = _exchange(
            _process, payload, remaining if cold else min(remaining, _QUERY_TIMEOUT)
        )
        output = _decode(result, ids, evidence)
        _failed = None
        return output
    except (
        OSError,
        RuntimeError,
        ValueError,
        ArithmeticError,
        TypeError,
        subprocess.SubprocessError,
    ):
        _stop()
        _failed, _retry_at = current, monotonic() + 30
        return []
    finally:
        _LOCK.release()
