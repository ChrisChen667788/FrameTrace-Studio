"""Playback stage regressions. Small local media only, no platform decoders."""

import io
import json
import struct
import subprocess
import zlib
from copy import deepcopy

import pytest
from PIL import Image

from frametrace import cg_playback_stage as pb
from frametrace import cg_playback_stage_media as media
from frametrace.cg_edit_next import signature
from frametrace.cg_edit_next_delivery import inventory
from frametrace.power_review.common import sha256, wave_data
from tools import cg_playback_stage as tool

W, H = 64, 36
N = 24
S = W * H * 3


def rgb(i):
    return bytes([i * 7, i * 5, i * 3]) * (S // 3)


def film():
    return {
        "assets": {
            "camera": {
                "frames": N,
                "fps": 24,
                "sha256": "c" * 64,
                "views": [[12, "wide"], [24, "drive"]],
            }
        },
        "fps": 24,
        "locks": [],
        "clips": [
            {
                "id": "a",
                "label": "wide",
                "start": 0,
                "stop": 12,
                "src": 0,
                "asset": "camera",
                "track": "V1",
                "speed": 1,
            },
            {
                "id": "b",
                "label": "drive",
                "start": 12,
                "stop": 24,
                "src": 12,
                "asset": "camera",
                "track": "V1",
                "speed": 1,
            },
        ],
    }


def ops(p):
    return {"base": signature(p), "operations": [{"op": "slip", "id": "a", "delta": 2}]}


def pack(tmp_path):
    ref = {"frames": N, "fps": 24, "camera": "c" * 64}
    path = tmp_path / "proxy.rgbz"
    table = pb.proxy_file(path, map(rgb, range(N)), ref, W, H)
    return path, table, ref


def store_at(tmp_path, budget=4 * S):
    path, t, r = pack(tmp_path)
    return pb.FrameStore(path, t, r, signature(t), budget), r


def player_at(tmp_path):
    store, ref = store_at(tmp_path)
    return media.Playback(film(), ref, store)


def voice():
    return struct.pack("<h", 7) * 48000


def movie(tmp_path):
    path = tmp_path / "take.mp4"
    command = pb.FF + [
        "-f",
        "rawvideo",
        "-s",
        f"{W}x{H}",
        "-pix_fmt",
        "rgb24",
        "-r",
        "24",
        "-threads",
        "1",
        "-i",
        "pipe:0",
        "-c:v",
        "libx264",
        "-threads",
        "1",
        "-pix_fmt",
        "yuv420p",
        str(path),
    ]
    subprocess.run(command, input=b"".join(map(rgb, range(N))), check=True, timeout=15)
    return path


def test_v1051_pin(tmp_path):
    """原片固定同名清单摘要|并列同名或换片后即拒绝|外部原始清单托管"""
    path = tmp_path / "take.mp4"
    path.write_bytes(b"abc")
    sums = tmp_path / "sums"
    line = f"{sha256(b'abc')}  take.mp4\n"
    sums.write_text(line)
    assert pb.pin(path, sums) == sha256(b"abc")
    sums.write_text(line * 2)
    with pytest.raises(ValueError):
        pb.pin(path, sums)
    sums.write_text(line)
    path.write_bytes(b"abd")
    with pytest.raises(ValueError):
        pb.pin(path, sums)


def test_v1052_identity(tmp_path):
    """普通文件身份及有界读取|拒绝链接替身与超限表|网络卷并发写入"""
    path = tmp_path / "a"
    path.write_bytes(b"012")
    alias = tmp_path / "alias"
    alias.symlink_to(path)
    assert pb.read_small(path, 3) == b"012"
    with pytest.raises(ValueError):
        pb.read_small(alias)
    with pytest.raises(ValueError):
        pb.read_small(path, 2)


def test_v1053_probe(tmp_path):
    """真实容器选流和画幅准入|读取 H.264 参数并拒绝双画轨和旋转标签|多路角度容器"""
    v = pb.picture(pb.probe(movie(tmp_path)))
    assert v["width"] == W and v["height"] == H
    with pytest.raises(ValueError):
        pb.picture([v, v])
    with pytest.raises(ValueError):
        pb.picture([dict(v, side_data_list=[{"rotation": 90}])])


def test_v1054_presentation():
    """按显示时间戳核验定帧包|允许编码顺序重排，拒绝重复时间与假帧长|可变时基播放器"""
    rows = [{"pts": i * 512, "duration": 512} for i in (0, 2, 1)]
    pb.timestamps(rows, "1/12288", 24, 3)
    rows[1]["duration"] = 256
    with pytest.raises(ValueError):
        pb.timestamps(rows, "1/12288", 24, 3)
    with pytest.raises(ValueError):
        pb.timestamps([rows[0]] * 2, "1/12288", 24, 2)


def test_v1055_binding(tmp_path):
    """双绑定机位数据和代理源|媒体正确但帧表换版会被拒绝|实拍与机位几何配准"""
    take = movie(tmp_path)
    camera = tmp_path / "log"
    camera.write_bytes(b"camera")
    p = film()
    p["assets"]["camera"]["sha256"] = pb.file_hash(camera)
    digest = pb.file_hash(take)
    ref = pb.binding(p, camera, take, digest)
    assert ref["frames"] == N and ref["camera"] != ref["file"]
    camera.write_bytes(b"edited")
    with pytest.raises(ValueError):
        pb.binding(p, camera, take, digest)


def test_v1056_proxy_size():
    """保持比例生成偶数代理画幅|验证非标准高度进位并阻止放大|非方形像素片源"""
    s = {"width": 1920, "height": 1080}
    assert pb.fit(s, 320) == (320, 180)
    assert pb.fit(s, 326) == (326, 184)
    with pytest.raises(ValueError):
        pb.fit(dict(s, width=120), 320)


def test_v1057_pipe():
    """二进制管道拼合短读|每次仅返回两个字节，缺尾样本拒绝|系统级管道故障"""

    class Partial(io.BytesIO):
        def read(self, n):
            return super().read(min(n, 2))

    assert pb.read_exact(Partial(b"abcdef"), 5) == b"abcde"
    with pytest.raises(ValueError):
        pb.read_exact(Partial(b"a"), 3)


def test_v1058_decode(tmp_path):
    """软件解码隔离源音并精确校帧数|核对缩放后像素块长度及额外帧拒绝|其他专业编码器"""
    path = movie(tmp_path)
    frames = list(pb.decode(path, 32, 18, N))
    assert len(frames) == N and len(frames[1]) == 32 * 18 * 3 and frames[0] != frames[1]
    with pytest.raises(ValueError):
        list(pb.decode(path, 32, 18, N - 1))


def test_v1059_proxy_encode(tmp_path):
    """逐帧独立无损代理写入|抽读压缩包复核 RGB 并保护同名文件|大盘掉电恢复"""
    path, table, ref = pack(tmp_path)
    pos, size, digest = table["blocks"][13]
    assert zlib.decompress(path.read_bytes()[pos : pos + size]) == rgb(13)
    assert digest == sha256(rgb(13))
    with pytest.raises(FileExistsError):
        pb.proxy_file(path, map(rgb, range(N)), ref, W, H)


def test_v1060_seek_index(tmp_path):
    """校验 seek 表连续偏移和源指纹|伪造重叠块或换源即拒绝|巨型索引分页"""
    path, t, r = pack(tmp_path)
    assert pb.validate_table(t, r, signature(t)) == path.stat().st_size
    with pytest.raises(ValueError):
        pb.validate_table(t, dict(r, fps=30), signature(t))
    t["blocks"][1][0] = 0
    with pytest.raises(ValueError):
        pb.validate_table(t, r, signature(t))


def test_v1061_store_open(tmp_path):
    """代理实体与索引共同复开|同长度位翻转不通过文件校验|异机存储复开"""
    path, t, r = pack(tmp_path)
    path.write_bytes(b"\0" + path.read_bytes()[1:])
    with pytest.raises(ValueError):
        pb.FrameStore(path, t, r, signature(t))


def test_v1062_inflate():
    """有界解包和原始帧检验|过度膨胀、附加尾包及错误摘要均拦截|其他代理压缩格式"""
    raw = rgb(3)
    z = zlib.compress(raw)
    for blob in [zlib.compress(bytes(S + 1)), z + b"x", z[:-1], zlib.compress(rgb(4))]:
        with pytest.raises(ValueError):
            pb.inflate(blob, S, sha256(raw))


def test_v1063_lru(tmp_path):
    """按实际 RGB 字节预算淘汰|二帧半预算只留两帧，刚访问的帧保留|进程总内存压力"""
    store, _ = store_at(tmp_path, S * 2 + S // 2)
    with store:
        for i in [0, 1, 0, 2, 0, 1]:
            assert store.frame(i) == rgb(i)
        assert (store.hits, store.misses, store.evictions, store.peak) == (
            2,
            4,
            2,
            S * 2,
        )
    assert store.used == 0


def test_v1064_stale_hit(tmp_path):
    """已缓存帧失效保护|原代理被替换时连缓存命中也拒绝并清空|跨网络卷元数据时延"""
    store, _ = store_at(tmp_path)
    with store:
        store.frame(4)
        replacement = tmp_path / "new"
        replacement.write_bytes(store.path.read_bytes())
        replacement.replace(store.path)
        with pytest.raises(ValueError):
            store.frame(4)
        assert store.used == 0


def test_v1065_prefetch(tmp_path):
    """双向预读不跨镜也不挤出当前帧|反向贴边停读，正向受缓存容量限制|异步 IO 调度"""
    store, _ = store_at(tmp_path)
    with store:
        assert store.prefetch(13, -1, 20, 12, 24) == [12]
        assert store.prefetch(13, 1, 20, 12, 24) == [14, 15, 16]
        n = store.misses
        store.frame(13)
        assert store.misses == n


def test_v1066_scrub():
    """拖动定位只保留最新请求|拒绝迟到回调和旧稿请求|触屏和外设实测"""
    q = pb.Scrub("a" * 64, 100)
    old = q.request(q.revision, 8)
    q.request(q.revision, 19)
    now = q.request(q.revision, 35)
    assert q.take() == now and q.take() is None
    assert not q.current(old) and q.current(now)
    assert not q.current((*now[:2], now[2] + 1))
    with pytest.raises(ValueError):
        q.request("b" * 64, 42)


def test_v1067_playclock():
    """用绝对纳秒控制播放、循环与反向|非整数帧率长时间不漂移，倒放准确停止|硬件声卡时钟"""
    assert pb.clock(1001 * 10**9, "30000/1001", 0, 40000) == (30000, False)
    assert pb.clock(10**9, 24, 10, 20, -1, True) == (15, False)
    assert pb.clock(10**9, 24, 10, 20, -1) == (10, True)


def test_v1068_navigation():
    """上一镜下一镜边界导航|切点前后两处及尾部限制|键盘映射实测"""
    idx = media.Index(film())
    assert pb.jump(idx, 11, 1) == 12 and pb.jump(idx, 12, -1) == 0
    assert pb.jump(idx, 15, -1) == 12 and pb.jump(idx, 23, 1) == 12


def test_v1069_locate(tmp_path):
    """有理数倒放源定位和间隙保护|分数入点倒放取整并拒绝空帧|运动插帧"""
    store, r = store_at(tmp_path)
    with store:
        p = film()
        p["clips"][0].update(src="17/2", speed="-1/2", stop=10)
        a = media.Playback(p, r, store)
        assert a.locate(4) == ("a", 6) and a.show(5) == rgb(6)
        with pytest.raises(ValueError):
            a.locate(11)


def test_v1070_live_slip(tmp_path):
    """将上轮移源预览直接接入 RGB 读取|同一记录帧可同时取原镜和新镜|实时视频输出设备"""
    player = player_at(tmp_path)
    with player.store:
        assert player.drag(**ops(film()))["changed"] == [[0, 12]]
        assert player.show(2) == rgb(4) and player.show(2, True) == rgb(2)
        assert player.show(18) == player.show(18, True)


def test_v1071_cancel(tmp_path):
    """撤销拖动复用原帧缓存|取消后无额外读盘且无法误提交|多层撤销面板"""
    a = player_at(tmp_path)
    with a.store:
        a.show(3)
        a.drag(**ops(film()))
        a.show(3)
        a.cancel()
        assert a.show(3) == rgb(3) and a.store.misses == 2
        with pytest.raises(ValueError):
            a.commit(film())


def test_v1072_commit(tmp_path):
    """预览确认前重新绑定实时项目|换稿拒绝，正确提交后新索引回读同像素|持久化并行写入"""
    a = player_at(tmp_path)
    with a.store:
        a.drag(**ops(film()))
        with pytest.raises(ValueError):
            a.commit(dict(film(), locks=["V1"]))
        expected = a.show(8)
        q = a.commit(film())
        b = media.Playback(q, {"frames": N, "fps": 24, "camera": "c" * 64}, a.store)
        assert b.show(8) == expected
        with pytest.raises(ValueError):
            a.drag(**ops(film()))


def test_v1073_wipe(tmp_path):
    """同帧原稿与改稿划像|分界两侧精确到像素且不重采样|色彩管理显示器"""
    store, _ = store_at(tmp_path)
    with store:
        frame = media.wipe(store, rgb(1), rgb(3), 25)
        assert frame.getpixel((24, 2)) == (7, 5, 3)
        assert frame.getpixel((25, 2)) == (21, 15, 9)


def test_v1074_pixel_loupe():
    """边缘钳制的像素放大镜|选中最右下角不裁空且原像素复制|屏幕缩放适配"""
    im = Image.new("RGB", (32, 32))
    im.putpixel((31, 31), (114, 8, 18))
    view = media.zoom(im, (31, 31), 8, 8, 4)
    assert view.size == (32, 32) and view.getpixel((28, 28)) == (114, 8, 18)


def test_v1075_exposure():
    """亮度两端裁切占比分开计算|纯黑、峰白与正常灰比例可核对|HDR 光学传递函数"""
    im = Image.new("RGB", (2, 2), "gray")
    im.putpixel((0, 0), (0, 0, 0))
    im.putpixel((1, 0), (255, 255, 255))
    assert media.clipping(im) == {"black": 0.25, "white": 0.25}


def test_v1076_delta_box():
    """差异定位至像素边界与通道均值|仅一个像素的红通道变化，拒绝尺寸不符|感知色差"""
    a = Image.new("RGB", (8, 8))
    b = a.copy()
    b.putpixel((2, 5), (120, 0, 0))
    assert media.delta(a, b) == {"box": [2, 5, 3, 6], "mad": 0.625}
    with pytest.raises(ValueError):
        media.delta(a, a.resize((4, 4)))


def test_v1077_freeze():
    """冻结区间在切点重置|跨切点相同帧不串计，片尾冻结保留|主动静帧意图识别"""
    assert media.freezes(["a"] * 8 + ["b"] * 5, {4}, 5) == [[8, 13]]


def test_v1078_cut_aware_jumps():
    """跳变排除正常硬切|同一幅差在切点与镜内分别处理|运动补偿阈值"""
    assert media.discontinuities([0, 68, 4, 68, 67], {3}, 67) == [1]


def test_v1079_detail():
    """细节边缘强度排除画框边界|常量白片与硬边图案区分|镜头景深标定"""
    sharp = Image.new("RGB", (30, 30), "white")
    assert media.sharpness(sharp) == 0
    sharp.paste("black", (8, 8, 16, 16))
    assert media.sharpness(sharp) > 0


def test_v1080_scan(tmp_path):
    """逐帧画质报告保留源地址|冻结片逐帧映射同一源并回报极黑|全分辨率人工复审"""
    p = film()
    p["clips"][0]["speed"] = 0
    store, ref = store_at(tmp_path)
    with store:
        q = media.scan(media.Playback(p, ref, store))
    assert q["freezes"] == [[0, 12]]
    assert q["frames"][8]["source"] == 0 and q["exposure"] == list(range(12))


def test_v1081_sample_edges():
    """非整帧音频分段边界|绝对采样时钟使相邻窗无缝相接|声音硬件时基"""
    assert media.audio_bounds(0, 1, "30000/1001") == (0, 1602)
    assert media.audio_bounds(1, 2, "30000/1001") == (1602, 3203)


def test_v1082_clip_dialogue():
    """按帧截取句轨样本且禁止短读|首尾不同样值与越界检查|跨卷长对白"""
    data = b"\0\0" * 2000 + b"\1\0" * 2000
    assert media.audio_cut(data, 1, 2, 24) == b"\1\0" * 2000
    with pytest.raises(ValueError):
        media.audio_cut(data[:-2], 1, 2, 24)


def test_v1083_waveform():
    """波形缩略保留双极值|不整除分箱保留最后一个负脉冲|真峰测量"""
    pcm = struct.pack("<5h", 0, 22, -17, 330, -800)
    assert media.peaks(pcm, 2) == [[0, 22], [-800, 330]]


def test_v1084_dialogue_binding(tmp_path):
    """配音摘要与整轨时长核对|仅少一个样点也不能混入|现场原声对位"""
    wav = tmp_path / "dialogue.wav"
    wav.write_bytes(wave_data(voice(), 48000))
    value = pb.file_hash(wav)
    assert media.dialogue(wav, film(), value) == voice()
    wav.write_bytes(wave_data(voice()[:-2], 48000))
    with pytest.raises(ValueError):
        media.dialogue(wav, film(), value)
    with pytest.raises(ValueError):
        media.dialogue(wav, film(), pb.file_hash(wav))


def test_v1085_track_guard():
    """画面差量不隐含改动其他轨|字幕改字或新叠层需独立复核|叠层和字幕重封装"""
    p = film()
    p["clips"].append(dict(p["clips"][0], id="t", track="T1", label="old"))
    q = deepcopy(p)
    q["clips"][-1]["label"] = "draft"
    with pytest.raises(ValueError):
        media.plan(p, q)
    q["clips"][-1]["track"] = "V2"
    with pytest.raises(ValueError):
        media.plan(p, q)


def test_v1086_local_jobs():
    """按切点和上限切分实际变更区间|连续脏区拆成不跨镜的小任务|跨机渲染队列"""
    p = film()
    q = deepcopy(p)
    q["clips"][0]["src"] = 1
    q["clips"][1]["src"] = 11
    result = media.plan(p, q, length=8)
    assert result["dirty_ranges"] == [[0, 24]]
    assert result["jobs"] == [[0, 8], [8, 12], [12, 20], [20, 24]]
    assert len(result["source_view_conflicts"]) == 2


def test_v1087_lossless_encode(tmp_path):
    """FFV1 无损局部画面和 PCM 同封装|真实编码器输出并禁止覆盖同名片段|高位深成片"""
    player = player_at(tmp_path)
    wav = tmp_path / "v.wav"
    wav.write_bytes(wave_data(voice()[:24000], 48000))
    reel = tmp_path / "v.mkv"
    with player.store:
        assert media.encode(player, 0, 6, wav, reel) == 6
        assert [s["codec_name"] for s in pb.probe(reel)] == ["ffv1", "pcm_s16le"]
        with pytest.raises(ValueError):
            media.encode(player, 0, 6, wav, reel)


def test_v1088_reel_clock(tmp_path):
    """封装时钟舍入与轨道数量复验|容忍毫秒时基舍入，拒绝缺音文件|专业时码封装"""
    pb.timestamps([{"pts": i} for i in (0, 42, 83, 125)], "1/1000", 24, 4, True)
    with pytest.raises(ValueError):
        pb.timestamps([{"pts": 0}, {"pts": 43}], "1/1000", 24, 2, True)
    with pytest.raises(ValueError):
        media.check_reel(movie(tmp_path), W, H, 24, 24, web=True)


def test_v1089_wrong_frame():
    """逐帧回读比对 RGB 并定位首错帧|等长交换与尾帧缺失拒绝|跨解码库一致性"""
    with pytest.raises(ValueError, match="1 帧"):
        media.compare_pixels(map(rgb, [1, 2]), map(rgb, [1, 3]))
    with pytest.raises(ValueError):
        media.compare_pixels(map(rgb, [1, 2]), map(rgb, [1]))
    assert len(media.compare_pixels((rgb(1),), (rgb(1),))) == 64


def test_v1090_audio_compare(tmp_path):
    """解码对白检验样点值和尾样点数|等长替换及长出一个样点拒绝|多通道母版"""
    player = player_at(tmp_path)
    wav = tmp_path / "v.wav"
    pcm = voice()[:24000]
    wav.write_bytes(wave_data(pcm, 48000))
    reel = tmp_path / "v.mkv"
    with player.store:
        media.encode(player, 0, 6, wav, reel)
    assert media.compare_pcm(reel, pcm) == sha256(pcm)
    with pytest.raises(ValueError):
        media.compare_pcm(reel, pcm[:-2] + bytes(2))
    with pytest.raises(ValueError):
        media.compare_pcm(reel, pcm[:-2])


def test_v1091_segment_receipt(tmp_path):
    """回执同时绑定记录区间、源帧、像素及声音|改源后记录起点与真实读入起点不同|独立签收"""
    player = player_at(tmp_path)
    with player.store:
        player.drag(**ops(film()))
        row = media.segment(player, voice(), 2, 9, tmp_path)
    assert row["record_to_source"] == list(range(4, 11))
    assert row["range"] == [2, 9] and row["samples"] == 14000
    assert row["sha256"] == pb.file_hash(tmp_path / row["file"])


def test_v1092_output_inventory(tmp_path):
    """绑定产物目录精确集合及大小|意外多出片段即阻止复开|第三方保管摘要"""
    tool.write(tmp_path / "playback.json", {"signed_off": False})
    key = tool.receipt(tmp_path)
    assert tool.open_checked(tmp_path, key) == {"signed_off": False}
    (tmp_path / "extra.mp4").write_bytes(b"x")
    with pytest.raises(ValueError):
        tool.open_checked(tmp_path, key)


def test_v1093_reopen_recompute(tmp_path):
    """复开后重算切点和任务清单|原时间线与派生时间线一致但任务被篡改时拒绝|异机协作"""
    p = film()
    tool.write(tmp_path / "timeline.json", p)
    bad = {"origin": signature(p), "revision": signature(p), "dirty_ranges": [[0, 1]]}
    with pytest.raises(ValueError, match="重排计划"):
        tool.reproduce(p, None, None, None, tmp_path, bad)


def test_v1094_redecode_original(tmp_path):
    """再解码原片逐帧核对随机访问代理|真实 MP4 二次解码及假源摘要拒绝|全分辨率独立解码器"""
    take = movie(tmp_path)
    ref = {
        "frames": N,
        "file": pb.file_hash(take),
        "stream": pb.picture(pb.probe(take)),
    }
    table = pb.prepare(take, ref, tmp_path, 32)
    with pb.FrameStore(tmp_path / "proxy.rgbz", table, ref, signature(table)) as store:
        key = tool.original_match(take, ref, store)
        assert key == signature([row[2] for row in table["blocks"]])
        with pytest.raises(ValueError):
            tool.original_match(take, dict(ref, file="f" * 64), store)


def test_v1095_review_movie(tmp_path):
    """H.264 和 AAC 离线全长代理|浏览器副本含全帧及对白，拒绝充当无损片段|浏览器真机播放"""
    wav = tmp_path / "v.wav"
    wav.write_bytes(wave_data(voice(), 48000))
    path = tmp_path / "web.mp4"
    player = player_at(tmp_path)
    with player.store:
        value = tool.website_movie(player, wav, path)
    assert pb.file_hash(path) == value and len(pb.probe(path, True)) == N
    with pytest.raises(ValueError):
        media.check_reel(path, W, H, 24, N)


def test_v1096_chapter_heat(tmp_path):
    """汇总每镜改动帧数及跳转秒数|跨镜局部范围分摊至两镜|折叠时间线导航"""
    player = player_at(tmp_path)
    with player.store:
        rows = tool.chapter_map(player, [[9, 14], [15, 17]])
    assert [row["dirty"] for row in rows] == [3, 4]
    assert rows[1]["seconds"] == 0.5


def test_v1097_local_viewer():
    """本地逐帧按钮和错机位定位|复核视图转义标记并保留帧上限与告警入口|Safari 高缩放和读屏"""
    page = tool.viewer(
        24,
        24,
        [{"label": "<img>", "frame": 12, "dirty": 2}],
        [{"clip": "a", "range": [10, 12]}],
    )
    assert "&lt;img&gt;" in page and "<img>" not in page
    assert 'data-t="10"' in page and 'max="23"' in page and "review.mp4" in page


def test_v1098_media_benchmark(tmp_path):
    """长片分散与邻近检索分栏计时|测量取像耗时并对每次结果核对缓存摘要|图形界面端到端延迟"""
    store, ref = store_at(tmp_path, budget=S * 21)
    with store:
        result = tool.benchmark(film(), ref, store, n=100)
    assert result["nearby"]["hits"] >= 1980 and result["scattered"]["operations"] == 300
    assert result["cache_peak_bytes"] <= S * 21


def test_v1099_trial_preflight(tmp_path):
    """端到端试剪禁止空重排出片|相互抵消移源时输出目录保持原状|多阶段交互审批"""
    store, ref = store_at(tmp_path)
    recipe = ops(film())
    recipe["operations"].append({"op": "slip", "id": "a", "delta": -2})
    before = set(tmp_path.iterdir())
    with store, pytest.raises(ValueError, match="无有效变化"):
        tool.trial(film(), recipe, ref, store, voice(), None, tmp_path)
    assert set(tmp_path.iterdir()) == before


def test_v1100_offline_replay(tmp_path, monkeypatch, capsys):
    """独立命令从原片到局部交接再完整复核|真实生成、重开、复算及同长篡改拒绝|第二台设备独立复核"""
    monkeypatch.setattr(tool, "checked_volume", lambda: tmp_path)
    project = tmp_path / "projects"
    project.mkdir()
    take = movie(tmp_path)
    sums = tmp_path / "sums"
    sums.write_text(f"{pb.file_hash(take)}  take.mp4\n")
    log = tmp_path / "camera"
    log.write_bytes(b"frame source")
    p = film()
    p["assets"]["camera"]["sha256"] = pb.file_hash(log)
    package = tmp_path / "pack"
    package.mkdir()
    files = {
        "timeline.json": json.dumps(p).encode(),
        "voice.wav": wave_data(voice(), 48000),
    }
    for name, raw in files.items():
        (package / name).write_bytes(raw)
    manifest = inventory(files, {"timeline.json": "timeline", "voice.wav": "voice"})
    tool.write(package / "manifest.json", manifest)
    recipe = tmp_path / "operations"
    tool.write(recipe, ops(p))
    out = project / "local"
    args = list(map(str, [take, sums, log, package, signature(manifest)]))
    tool.main(["edit", *args, str(recipe), str(out), "--width", "32"])
    digest = json.loads(capsys.readouterr().out)["digest"]
    verify = ["verify", *args, str(out), digest]
    tool.main(verify)
    check = json.loads(capsys.readouterr().out)
    assert check["checked_frames"] == 12 and check["checked_samples"] == 24000
    assert check["decoded_source_frames"] == 24 and not check["signed_off"]
    reel = next(out.glob("*.mkv"))
    raw = reel.read_bytes()
    reel.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
    with pytest.raises(ValueError):
        tool.main(verify)
