"""Private offline proxy writer, bounded random access and rational frame clock."""

import contextlib
import hashlib
import json
import math
import os
import subprocess
import zlib
from collections import OrderedDict
from pathlib import Path

from .advisor.cases_core import integer, items, need, sha
from .cg_edit_next import ledger, rate, rational, signature
from .power_review.common import fields, sha256

MAX_FRAMES = 100000
MAX_RGB = 1280 * 720 * 3
CACHE = 8 * 1024 * 1024
# Software decoders and one filter thread; never inherit FFmpeg's GPU selection.
FF = [
    "ffmpeg",
    "-nostdin",
    "-loglevel",
    "error",
    "-xerror",
    "-n",
    "-filter_threads",
    "1",
    "-filter_complex_threads",
    "1",
]


def identity(path):
    path = Path(path)
    need(path == path.resolve() and path.is_file(), "需要绝对路径和普通文件")
    st = path.stat()
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def read_small(path, limit=16 * 1024**2):
    stamp = identity(path)
    need(stamp[2] <= limit, "输入过大")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    need(len(data) == stamp[2] and identity(path) == stamp, "读取期间文件变化")
    return data


def file_hash(path):
    stamp = identity(path)
    with path.open("rb") as f:
        value = hashlib.file_digest(f, "sha256").hexdigest()
    need(identity(path) == stamp, "摘要期间文件变化")
    return value


def pin(path, checksums):
    expected = []
    for entry in read_small(checksums).decode("utf-8").splitlines():
        value, sep, name = entry.partition("  ")
        if sep and name == path.name:
            expected.append(sha(value))
    need(
        len(expected) == 1 and expected[0] == file_hash(path),
        "同名摘要冲突、缺失或原片变化",
    )
    return expected[0]


def _input(path):
    identity(path)
    kind = {".mov": "mov", ".mp4": "mov", ".mkv": "matroska"}.get(path.suffix.lower())
    need(kind, "仅允许本地 MP4、MOV、MKV")
    return [
        "-protocol_whitelist",
        "file,pipe",
        "-f",
        kind,
        "-threads",
        "1",
        "-i",
        str(path),
    ]


def probe(path, packets=False):
    command = ["ffprobe", "-v", "error", "-of", "json"]
    if packets:
        command += [
            "-select_streams",
            "v:0",
            "-read_intervals",
            f"%+#{MAX_FRAMES + 1}",
            "-show_entries",
            "packet=pts,duration",
        ]
    else:
        command += [
            "-show_entries",
            "stream=index,codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,nb_frames,time_base,start_time,sample_rate,channels,pix_fmt,color_space,sample_aspect_ratio:stream_side_data=rotation",
        ]
    result = subprocess.run(
        command + _input(path), stdout=subprocess.PIPE, timeout=45, check=True
    )
    return json.loads(result.stdout)["packets" if packets else "streams"]


def picture(streams):
    video = [s for s in streams if s["codec_type"] == "video"]
    need(len(video) == 1, "需唯一画轨")
    v = video[0]
    need(v["codec_name"] in ("h264", "hevc", "ffv1"), "未经验证的画轨编码")
    need(
        all(x.get("rotation", 0) == 0 for x in v.get("side_data_list", [])),
        "请先校正旋转",
    )
    need(v.get("sample_aspect_ratio", "1:1") in ("1:1", "N/A"), "仅支持方形像素")
    integer(v["width"], 2, 4096)
    integer(v["height"], 2, 2160)
    rate(v["r_frame_rate"])
    need(rational(v["time_base"]) > 0, "时基异常")
    return v


def timestamps(rows, clock, fps, count, rounded=False, *, require_duration=False):
    """Check presentation order independently of encoded B-frame packet order."""
    tick = rational(clock) * rate(fps)
    need(0 < tick <= 1 and len(rows) == integer(count, 1, MAX_FRAMES), "包数或时基错误")
    points = sorted(integer(x["pts"]) for x in rows)
    need(len(set(points)) == count, "重复时间戳")
    for i, x in enumerate(points):
        need(abs(tick * x - i) <= (tick / 2 if rounded else 0), "画面时间戳偏离")
    if not rounded or require_duration or any("duration" in x for x in rows):
        period = 1 / tick
        durations = {math.floor(period), math.ceil(period)} if rounded else {period}
        need(all(integer(x.get("duration"), 1) in durations for x in rows), "帧长异常")
        last = max(rows, key=lambda row: row["pts"])
        # Matroska rounds PTS and usually truncates packet length. Bound both
        # errors explicitly, never accumulate rounded durations over the reel.
        end = last["pts"] + last["duration"]
        need(abs(end - count * period) <= (1 if rounded else 0), "尾包时间错误")


def check_clock(path, stream, fps, n):
    period = 1 / (rational(stream["time_base"]) * rate(fps))
    rounded = path.suffix.lower() == ".mkv" and period.denominator != 1
    timestamps(
        probe(path, True), stream["time_base"], fps, n, rounded, require_duration=True
    )


def binding(project, camera_log, path, expected):
    """Bind the planned camera track and separately pinned physical take."""
    stamp = identity(path)
    media = file_hash(path)
    need(media == sha(expected), "原片摘要不符")
    rows = ledger(project)
    need(
        "V1" in rows and all(c["asset"] == "camera" for c in rows["V1"]),
        "主轨含未绑定源",
    )
    asset = project["assets"]["camera"]
    need(asset["sha256"] == file_hash(camera_log), "机位记录换版")
    stream = picture(probe(path))
    fps = asset["fps"]
    need(
        rate(fps) == rate(stream["r_frame_rate"]) == rate(stream["avg_frame_rate"]),
        "源帧率不一致",
    )
    n = asset["frames"]
    need(int(stream.get("nb_frames", n)) == n, "源帧数不一致")
    check_clock(path, stream, fps, n)
    need(identity(path) == stamp, "媒体绑定期间原片变化")
    return {
        "file": media,
        "camera": asset["sha256"],
        "frames": n,
        "fps": fps,
        "stream": stream,
    }


def fit(stream, width):
    integer(width, 32, 1280)
    h = stream["height"]
    w = stream["width"]
    need(width % 2 == 0 and width <= w, "代理宽度需为偶数且不得放大")
    height = 2 * round(width * h / (2 * w))
    integer(height, 2, 720)
    return width, height


def read_exact(pipe, count):
    integer(count, 1, MAX_RGB)
    data = bytearray()
    while len(data) < count:
        piece = pipe.read(count - len(data))
        need(piece, "截断的 RGB 帧")
        data.extend(piece)
    return bytes(data)


def decode(path, w, h, n):
    """Stream software RGB24, refusing premature EOF and extra frames."""
    stamp = identity(path)
    block = integer(w, 2, 1280) * integer(h, 2, 720) * 3
    integer(n, 1, MAX_FRAMES)
    args = (
        FF
        + ["-hwaccel", "none", "-noautorotate"]
        + _input(path)
        + [
            "-map",
            "0:v:0",
            "-an",
            "-sn",
            "-dn",
            "-vf",
            f"scale={w}:{h}:flags=bicubic,format=rgb24",
            "-fps_mode",
            "passthrough",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "pipe:1",
        ]
    )
    with subprocess.Popen(args, stdout=subprocess.PIPE) as proc:
        try:
            for _ in range(n):
                yield read_exact(proc.stdout, block)
            need(not proc.stdout.read(1), "画面过长")
            need(proc.wait(timeout=20) == 0, "解码失败")
        finally:
            if proc.poll() is None:
                proc.kill()
    need(identity(path) == stamp, "解码期间文件变化")


def proxy_file(path, frames, ref, w, h):
    """Write independent zlib packets with raw RGB checksums for random seeks."""
    block = integer(w, 2, 1280) * integer(h, 2, 720) * 3
    index = []
    n = integer(ref["frames"], 1, MAX_FRAMES)
    with path.open("xb") as out:
        for raw in frames:
            need(len(raw) == block and len(index) < n, "代理记录大小异常")
            blob = zlib.compress(raw, 1)
            index.append([out.tell(), len(blob), sha256(raw)])
            out.write(blob)
        need(len(index) == n, "代理未写全")
        out.flush()
        os.fsync(out.fileno())
    return {
        "version": 1,
        "width": w,
        "height": h,
        "source": signature(ref),
        "blocks": index,
        "file": file_hash(path),
    }


def validate_table(table, ref, expected):
    need(signature(table) == sha(expected), "索引摘要错误")
    fields(table, "version width height source blocks file")
    need(
        table["version"] == 1 and table["source"] == signature(ref),
        "代理版本或片源不符",
    )
    size = integer(table["width"], 2, 1280) * integer(table["height"], 2, 720) * 3
    rows = items(table["blocks"], MAX_FRAMES)
    need(len(rows) == ref["frames"], "索引缺帧")
    end = 0
    for offset, length, value in rows:
        need(integer(offset) == end, "索引不连续")
        end += integer(length, 1, size + 2048)
        sha(value)
    return end


def inflate(blob, limit, expected):
    integer(limit, 1, MAX_RGB)
    stream = zlib.decompressobj()
    try:
        raw = stream.decompress(blob, limit + 1)
    except zlib.error as exc:
        raise ValueError("代理记录损坏") from exc
    need(
        len(raw) == limit
        and stream.eof
        and not stream.unused_data
        and not stream.unconsumed_tail
        and sha256(raw) == expected,
        "代理像素或压缩包异常",
    )
    return raw


class FrameStore:
    """Single-reader byte-bounded LRU. No frame data is shared across sources."""

    def __init__(self, path, table, ref, expected, budget=CACHE):
        self.path = path
        end = validate_table(table, ref, expected)
        self.stamp = identity(path)
        need(
            self.stamp[2] == end and file_hash(path) == table["file"], "代理文件已变更"
        )
        self.key = expected
        self.source = table["source"]
        self.frames = tuple(tuple(row) for row in table["blocks"])
        self.width = table["width"]
        self.height = table["height"]
        self.block = self.width * self.height * 3
        self.budget = integer(budget, self.block, 256 * 1024**2)
        self._lru = OrderedDict()
        self.hits = self.misses = self.evictions = self.peak = 0
        self._stream = path.open("rb")

    def close(self):
        self._stream.close()
        self._lru.clear()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    @property
    def used(self):
        return self.block * len(self._lru)

    def frame(self, i):
        integer(i, 0, len(self.frames) - 1)
        need(not self._stream.closed, "代理已关闭")
        try:
            stamp = identity(self.path)
        except (OSError, ValueError):
            self.close()
            raise
        if stamp != self.stamp:
            self.close()
            raise ValueError("代理已变化，须重建")
        if i in self._lru:
            self.hits += 1
            self._lru.move_to_end(i)
            return self._lru[i]
        self.misses += 1
        pos, size, expected = self.frames[i]
        self._stream.seek(pos)
        raw = inflate(self._stream.read(size), self.block, expected)
        need(identity(self.path) == self.stamp, "缓存在读入期间失效")
        while self.used + self.block > self.budget:
            self._lru.popitem(last=False)
            self.evictions += 1
        self._lru[i] = raw
        self.peak = max(self.peak, self.used)
        return raw

    def prefetch(self, i, direction, count, lo, hi):
        """Warm nearby source frames without displacing current frame or crossing a cut."""
        need(direction in (-1, 1), "预读方向错误")
        integer(hi, integer(lo) + 1, len(self.frames))
        integer(i, lo, hi - 1)
        self.frame(i)
        warm = []
        for d in range(1, min(integer(count, 0, 256) + 1, self.budget // self.block)):
            pos = i + d * direction
            if not lo <= pos < hi:
                break
            self.frame(pos)
            warm.append(pos)
        return warm


class Scrub:
    """Drop superseded seek requests; never present a stale decoded response."""

    def __init__(self, revision, limit):
        self.revision = sha(revision)
        self.limit = integer(limit, 1)
        self.latest = None
        self.seq = 0
        self.pending = None

    def request(self, revision, t):
        need(revision == self.revision, "旧稿定位")
        integer(t, 0, self.limit - 1)
        self.seq += 1
        self.pending = self.latest = (revision, self.seq, t)
        return self.pending

    def take(self):
        job = self.pending
        self.pending = None
        return job

    def current(self, job):
        return job is not None and job == self.latest


def clock(elapsed_ns, fps, lo, hi, speed=1, loop=False):
    integer(hi, integer(lo) + 1)
    v = rational(speed)
    steps = math.floor(integer(elapsed_ns, 0, 10**18) * rate(fps) * abs(v) / 10**9)
    width = hi - lo
    ended = not loop and steps >= width
    offset = steps % width if loop else min(width - 1, steps)
    return (lo + offset if v >= 0 else hi - 1 - offset), ended


def jump(index, t, direction):
    from bisect import bisect_left, bisect_right

    starts = index.starts["V1"]
    integer(t)
    need(direction in (-1, 1), "无效跳转")
    pos = bisect_right(starts, t) if direction == 1 else bisect_left(starts, t) - 1
    return starts[max(0, min(len(starts) - 1, pos))]


def prepare(source, ref, out, width=320):
    import shutil

    w, h = fit(ref["stream"], width)
    count = integer(ref["frames"], 1, MAX_FRAMES)
    need(
        shutil.disk_usage(out).free > (w * h * 3 + 2048) * count + 4 * 1024**3,
        "代理空间不足",
    )
    need(file_hash(source) == ref["file"], "建代理前原片变化")
    with contextlib.closing(decode(source, w, h, count)) as frames:
        table = proxy_file(out / "proxy.rgbz", frames, ref, w, h)
    need(file_hash(source) == ref["file"], "建代理后原片变化")
    with (out / "proxy.json").open("x") as f:
        json.dump(table, f)
    return table
