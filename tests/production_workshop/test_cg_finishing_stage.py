import json

import pytest
from PIL import Image

from frametrace.cg_render import digest
from frametrace.fusion import sha
from tools import cg_finishing_stage as io
from tools import cg_stage_room as room

np = pytest.importorskip("numpy")
m = pytest.importorskip("frametrace.cg_finishing_stage")
q = pytest.importorskip("frametrace.cg_finishing_stage_qc")


def frame(i=1):
    pose = np.eye(4).ravel().tolist()
    return {
        "frame": i,
        "camera": pose,
        "drum": pose,
        "drive": pose,
        "lens": 36,
        "view": "floor",
        "distance": 5,
        "fstop": 2,
    }


def mesh(n=20, key=0):
    return m.Surface(np.full((n, n), 4.0), np.full((n, n), key))


def gray(n=100):
    return np.full((20, 20, 3), n, np.uint8)


def observations(a=100, b=100, c=100, d=100):
    return q.measure(np.ones((20, 20), bool), *map(q.color, map(gray, (a, b, c, d))))


def report(n=100):
    return q.diagnose(
        [frame(), frame(2)], [mesh(), mesh()], [gray(), gray(n)], [gray(), gray()]
    )[0]


def test_v1101_handed():
    """相机刚体坐标验真|拒绝镜像与剪切投影|实测镜头外参"""
    for mtx in (np.diag([1, -1, 1, 1]), np.eye(4) + np.eye(4, k=1)):
        with pytest.raises(ValueError):
            m.rigid(mtx)


def test_v1102_axes():
    """Blender 视轴转向与图像坐标换算|右上前方点变到正深度与屏幕上部|传感器偏移"""
    assert np.allclose(m.pose(frame(), "static") @ [1, 1, -2, 1], [1, -1, 2, 1])


def test_v1103_parent():
    """筒壳随滚筒转动，传动件保持独立|更改筒体父轴后对比三组变换|柔性密封件"""
    p = frame()
    p["drum"] = np.diag([-1, -1, 1, 1]).ravel().tolist()
    assert np.array_equal(m.pose(p, "shell"), m.pose(p, "drum"))
    assert not np.array_equal(m.pose(p, "shell"), m.pose(p, "drive"))


def test_v1104_gate():
    """36 mm 横向片门与半像素中心|两种帧宽复核焦距和主点|变形宽银幕镜头"""
    for w in [320, 3840]:
        K = m.lens(frame(), w, w * 9 // 16)
        assert K[0, 0] == w and K[0, 2] == (w - 1) / 2


def test_v1105_transform():
    """批量转换装配顶点并拒绝无效浮点|相机平移后核对梁端坐标|超大装置精度"""
    a = np.eye(4)
    a[0, 3] = -2
    assert np.allclose(m.project(np.array([[2, 1, 3]]), a), [[0, 1, 3]])
    with pytest.raises(ValueError):
        m.project(np.array([[np.nan, 1, 3]]), a)


def test_v1106_clip():
    """近裁面切割穿越相机的三角面|一顶点越界切成两个面，背后面剔除|近平面容差"""
    x = np.array([[[1, 0, 1], [0, 1, 1], [0, 0, -1]]], float)
    p = np.concatenate(list(m.clip(np.concatenate([x, x - 4]), 0.5)))
    assert p.shape == (2, 3, 3) and p[:, :, 2].min() == 0.5


def test_v1107_perspective():
    """透视校正深度插值|斜面中心对照倒数插值并忽略退化面|非平面曲面"""
    buf = mesh(5).depth
    m.raster(
        buf, np.array([[[0, 0, 1], [8, 0, 2], [0, 8, 2]], [[0, 0, 0.1]] * 3]), np.eye(3)
    )
    assert buf[1, 1] == pytest.approx(4 / 3) and buf[4, 4] == 4


def test_v1108_memory():
    """按候选像素拆分大三角批次|极小容量分块与原计算逐点一致|生产峰值内存"""
    t = np.array([[[0, 0, 2], [20, 0, 2], [0, 20, 2]]] * 4, float)
    a, b = mesh(8).depth, mesh(8).depth
    m.raster(a, t, np.eye(3), 64)
    m.raster(b, t, np.eye(3))
    assert np.array_equal(a, b)
    with pytest.raises(ValueError):
        m.raster(a, t, np.eye(3), 63)


def test_v1109_occlusion():
    """遮挡合成保留最近部件及同深度顺序|前中后三层换位|透明遮罩"""
    buf = mesh(5)
    m.merge(buf, np.full((5, 5), 2.0), 1)
    m.merge(buf, np.full((5, 5), 2.0), 2)
    assert (buf.labels == 1).all()
    m.merge(buf, np.eye(5) + 1.5, 3)
    assert buf.labels[0, 0] == 1 and buf.labels[0, 1] == 3


def files(tmp_path):
    raw = np.zeros((3, 11), "<f")
    raw[:, :3] = [[-1, 1, -2], [1, 1, -2], [0, -1, -2]]
    for k in m.GROUPS:
        raw.tofile(tmp_path / (k + ".bin"))
    (tmp_path / "triangles.json").write_text(json.dumps(dict.fromkeys(m.GROUPS, 1)))


def test_v1110_mesh(tmp_path):
    """三角缓存步距及指纹核对|定位单个丢字节的网格|导出源独立签章"""
    files(tmp_path)
    counts, pins = m.mesh_table(tmp_path)
    assert len(pins) == 4 and sum(counts.values()) == 4
    (tmp_path / "drive.bin").write_bytes(b"bad")
    with pytest.raises(ValueError):
        m.mesh_table(tmp_path)


def test_v1111_covered(tmp_path):
    """按流读取四层网格并输出深度底图|三角内外分别命中和留空|动态开盖课件"""
    files(tmp_path)
    buf = m.surface(tmp_path, m.mesh_table(tmp_path)[0], frame(), (10, 10))
    assert buf.labels[2, 5] == 0 and buf.labels[8, 0] == -1


def test_v1112_inverse():
    """用像素中心反投影到相机空间|给定焦距和深度解析回读|畸变校正"""
    out = m.unproject(([4], [6]), np.array([11]), m.lens(frame(), 11, 9))
    assert np.allclose(out, [1, 0, 11])


def test_v1113_parallax():
    """跨帧同表面对应和运动方向|相机横移 1 m 对应投影 5 像素|大幅运动实拍"""
    b = frame(2)
    b["camera"][3] = 1
    assert np.allclose(m.reprojection(frame(), b, mesh())[5, 6], [11, 5, 4])


def test_v1114_cut_guard():
    """镜头切换和缺帧隔离|拒绝 F240 与 F241，同机位跳号也拒绝|溶解转场"""
    for a, b in [(240, 241), (1, 3)]:
        with pytest.raises(ValueError):
            m.reprojection(frame(a), frame(b), mesh())


def test_v1115_visibility():
    """重投影边界、身份和深度一致性|视野外、被遮挡及身份变更各失效一个点|亚像素细杆"""
    a, b = mesh(), mesh()
    uv = m.reprojection(frame(), frame(2), b)
    uv[0, 0, 0] = -5
    a.depth[1, 1] = 2
    a.labels[2, 2] = 1
    assert m.visible(a, b, uv).sum() == 397


def test_v1116_bilinear():
    """前帧亚像素颜色重采样|半像素落点对照四角均值|细纹抗锯齿"""
    a = gray(0)
    a[0, 0] = 100
    assert (m.sample(a, np.array([[[0.5, 0.5, 1]]])) == 25).all()


def test_v1117_flow():
    """提取运动中值、尾部与方向|仅已匹配点入统计，无对应返回缺测|滚动快门"""
    b = frame(2)
    b["camera"][7] = 1
    uv = m.reprojection(frame(), b, mesh())
    x = m.motion(uv, mesh().depth > 0)
    assert x["p95_px"] == pytest.approx(5) and np.allclose(x["flow_xy"], [0, -5])
    assert m.motion(uv, mesh().depth < 0) is None


def test_v1118_levels():
    """分离黑场压死和高光剪切|恒黑及恒白不重复告警|HDR 监看"""
    a, b = m.loss_mask(np.array([0, 25, 220, 255]), np.array([1, 4, 250, 254]))
    assert a.tolist() == [False, True, False, False] and b.tolist() == [
        False,
        False,
        True,
        False,
    ]


def test_v1119_chroma():
    """提取独立于中性亮度的色偏|灰阶平移近零，红色单通道变化能检出|现场校色"""
    a, b = q.color(gray()), q.color(gray(150))
    assert np.max(q.chroma(a, b)) < 1e-6
    b[:, :, 0] += 100
    assert np.min(q.chroma(a, b)) > 60


def test_v1120_edges():
    """纹理测量排除物体轮廓和边界回卷|中心孔周边和最外圈全部无效|复杂反射表面"""
    v = np.ones((9, 9), bool)
    v[4, 4] = False
    k = q.guard_mask(v)
    assert k.sum() == 44 and not k[4, 3] and not k[0].any()


def test_v1121_texture():
    """相对独立参考评估细节突降|梯度消失与缺少有效纹理分开报告|镜头 MTF 实测"""
    t = np.indices((20, 20))[0] * 10.0
    ok = np.ones_like(t, bool)
    assert q.texture(t, t * 0, t, t, ok) < 0.3
    assert q.texture(t, t, t, t * 0, ok) is None


def test_v1122_bands():
    """暗部、中调和亮部分开定位|边界灰阶各归一档，不重复计数|场景线性色彩"""
    t = np.array([0, 41, 42, 179, 180, 255])
    s = q.band_stats(t >= 0, t, t)
    assert [r["samples"] for r in s.values()] == [2, 2, 2] and s["bright"][
        "mean"
    ] == 217.5


def test_v1123_subtraction():
    """消除独立试渲已有的亮度变化|参考与生产同幅下降时净误差为零|独立第二台渲染"""
    r = observations(180, 50, 160, 30)
    assert np.max(abs(r["net"])) < 1e-6


def test_v1124_common_clipping():
    """只追踪新增的阴影和高光损失|参考同样过曝时扣除|高反射镜面实物"""
    assert observations(80, 255)["clipped"].all()
    assert not observations(80, 255, 80, 255)["clipped"].any()


def test_v1125_sparse():
    """部件低覆盖时返回证据不足|少于 64 个样本阻断判断|小型紧固件放大检查"""
    a = observations()
    s = q.profile(a, np.indices((20, 20))[0] < 3)
    assert q.flags(s) == ["sparse"] and "mean" not in s


def test_v1126_spatial():
    """按区域核对亮度变化分位和分母|变化只落半个部件|独立像素标注"""
    a = observations()
    a["net"][:10] = -60
    row = q.profile(a, a["visible"])
    assert row["abs_p95"] == 60 and row["dark_fraction"] == 0.5 and row["mean"] == -30


def test_v1127_screen():
    """分开标记局部变暗、过亮及黑白损失|亮度双向对照并检查感知标签|多场景误报率"""
    for n, checks in [(1, ["dark", "crushed"]), (255, ["bright", "clipped"])]:
        a = observations(120, n)
        assert q.flags(q.profile(a, a["visible"])) == checks


def test_v1128_grid():
    """不整除边缘切块并排除低覆盖区|检查角块、缺测和反向变化|小于一个网格的异常"""
    s = observations(100, 150)
    s["visible"][:7, :7] = False
    t = q.tile_grid(s, 7)
    assert t.shape == (3, 3) and not t[0, 0] and t[-1, -1] == pytest.approx(50)


def test_v1129_clusters():
    """同向连通区聚类和峰值定位|相邻反向偏差不合并，边框不越界|自动分割语义区域"""
    x = q.regions(np.array([[50, 75, -40], [0, 0, -50]]), 10, (16, 26))
    assert len(x) == 2 and x[0]["center"] == [15, 5] and x[1]["box"] == [20, 0, 26, 16]


def test_v1130_map():
    """差异图用冷暖色与灰色区分变化及无效点|检查正负响应、无效掩码|色觉障碍可读性"""
    a = observations(120, 190)
    a["net"][1, :] = -80
    a["visible"][2, :] = False
    rgb = q.heat(a)
    assert (
        rgb[0, 0, 0] > rgb[0, 0, 2]
        and rgb[1, 0, 2] > rgb[1, 0, 0]
        and rgb[2, 0].tolist() == [86, 85, 94]
    )


def test_v1131_identity():
    """运动校正后按部件汇总异常|静态一致对照与局部误差对比|多材质漫反射"""
    r = report(1)
    assert r["groups"]["static"]["tracked"] == 400 and r["visible_groups"] == 1
    assert r["coverage"] == 1 and r["groups"]["static"]["mean"] == pytest.approx(-99)


def test_v1132_decision():
    """缺深度、告警、常规画面三态分流|缺失几何不产生正常结论|导演独立评议"""
    assert q.decision(report()) == "no_trigger"
    assert q.decision(report(0)) == "inspect"
    assert q.decision(report() | {"coverage": 0.50}) == "unresolved"


def test_v1133_fine_pattern():
    """独立识别模糊及锐化变化|亮度平稳时仍可定位纹理异常|真实拉焦意图"""
    for v in [0.35, 2.4]:
        assert q.decision(report() | {"texture_ratio": v}) == "inspect"


def test_v1134_cut_windows():
    """五个切点内外分侧跟踪|只复核一侧时保留另一侧未就绪|全片精渲"""
    w = q.windows(240)
    assert w[0] == {
        "cut": 241,
        "before": [239, 240],
        "after": [241, 242],
        "ready": [True, False],
    }
    assert len(w) == 5 and all(all(k["ready"]) for k in q.windows(1440))


def test_v1135_cache():
    """混合快门窗口生成隔离复验参数|保留原运动模糊与切点关快门|独立 GPU 补片"""
    t = q.attempts([239, 240])
    assert [r["shutter"] for r in t] == [0.36, 0] and not any(
        r["persistent"] for r in t
    )


def test_v1136_schedule():
    """排除常规镜头及几何不足的自动补片|仅技术异常提供复验建议，拒绝重复窗口|人工排单"""
    assert not q.plan([report()])
    assert not q.plan([report() | {"visible_groups": 0}])[0]["probe"]
    with pytest.raises(ValueError):
        q.plan([report(), report()])


def test_v1137_cost():
    """按已有逐帧实耗去重估算补片|复用帧号只计一次，不创建订单|异构算力估算"""
    p = q.plan([report(0)])
    assert q.cost(p + p, {1: {"seconds": 23}, 2: {"seconds": 45}}) == {
        "frames": [1, 2],
        "prior_gpu_seconds": 68,
        "scheduled": False,
    }


def test_v1138_retention():
    """补片退化检查及人工复核分流|跟踪样本减少 10% 拒绝替片|原始 GPU 帧"""
    old = report(0)
    new = report()
    assert q.compare(old, new) == {
        "lost": [],
        "status": "manual_review",
        "signed_off": False,
        "replace": False,
    }
    new["groups"]["static"]["tracked"] = 360
    assert q.compare(old, new)["status"] == "hold"
    with pytest.raises(ValueError):
        q.compare(old, new | {"pair": [5, 6]})


def bindings():
    return (
        frame(),
        {
            "frame": 1,
            "engine": "CYCLES",
            "spp_limit": 32,
            "shutter": 0,
            "focus_m": 5,
            "lens_mm": 36,
            "fstop": 2,
            "camera": "floor",
            "exposure": 0,
        },
        {
            "frame": 1,
            "camera": "floor",
            "a": {"ctrl": {"ev": 0}, "transform": {"processor": "test"}},
        },
    )


def test_v1139_optics():
    """有效焦距、光圈和焦平面对照|错焦参数与正确原件对照|真实镜头呼吸"""
    a, b, c = bindings()
    io.bind(a, b, c)
    for k in ["lens_mm", "focus_m", "fstop"]:
        with pytest.raises(ValueError):
            io.bind(a, b | {k: 4}, c)


def test_v1140_sample():
    """采样、快门、曝光与引擎锁定|四种降级均拒绝|实测有效采样数"""
    a, b, c = bindings()
    for k, val in [
        ("engine", "WORKBENCH"),
        ("exposure", 1),
        ("spp_limit", 1),
        ("shutter", 0.36),
    ]:
        with pytest.raises(ValueError):
            io.bind(a, b | {k: val}, c)


def test_v1141_locate():
    """从已封段文件定位原始帧内序号|连续段求偏移，拒绝跨镜和重段|异地对象存储"""
    item = ("0238-0240.mp4", "a" * 64)
    assert io.segment_map([item])[240] == (*item, 2, 3)
    for bad in [[item, item], [("0240-0243.mp4", "a" * 64)]]:
        with pytest.raises(ValueError):
            io.segment_map(bad)


def test_v1142_native_crop():
    """缩略告警点映射回 4K 原始裁片|四边夹限和中心点映射|独立显卡审看"""
    assert io.native_box([195, 65]) == [2154, 678, 384, 216]
    assert io.native_box([319, 179]) == [3456, 1944, 384, 216]
    assert io.native_box([0, 0]) == [0, 0, 384, 216]


def test_v1143_media(tmp_path):
    """原片局部抽取前校验对象身份和范围|错版原件与越界裁切均拒绝|全片交付容器"""
    p = tmp_path / "a.mp4"
    p.write_bytes(b"not a movie")
    with pytest.raises(ValueError, match="片源"):
        io.frame(tmp_path, (p.name, "a" * 64, 0, 1))
    with pytest.raises(ValueError, match="越界"):
        io.frame(tmp_path, (p.name, sha(p), 0, 1), [3839, 120, 3, 2])


def test_v1144_display():
    """跨切点独立参考的显示配置一致性|拒绝多套 OCIO 配置与未降噪参考|监视器标定"""
    trial = {
        "denoise": True,
        "samples": 16,
        "job": "a",
        "frames": [{"a": {"transform": {"config_sha256": "same"}}}],
    }
    assert io.match_reference(trial, trial) == "same"
    with pytest.raises(ValueError):
        io.match_reference(trial | {"denoise": False}, trial)
    trial["frames"].append({"a": {"transform": {"config_sha256": "other"}}})
    with pytest.raises(ValueError):
        io.match_reference(trial, trial)


def test_v1145_dynamic():
    """动态剖切遮挡隔离|拒绝将完整筒体外壳深度用于内部机位|颗粒和液面的逐帧深度"""
    a, b, c = bindings()
    logs = {1: b, 2: b | {"frame": 2, "shutter": 0.36}}
    ex = {1: c, 2: c | {"frame": 2}}
    poses = [a | {"cut": False}, a | {"frame": 2, "cut": False}]
    assert io.eligible([1, 2], logs, poses, ex)
    poses[1]["cut"] = True
    assert not io.eligible([1, 2], logs, poses, ex)
    with pytest.raises(ValueError, match="连续"):
        io.eligible([1], logs, poses, ex)


def test_v1146_transform():
    """同机位独立参考的处理器漂移保护|切点同侧两帧处理器不同时停止|色彩管理软件换版"""
    a, b, c = bindings()
    table = [a | {"cut": False}, a | {"frame": 2, "cut": False}]
    other = {
        "frame": 2,
        "camera": "floor",
        "a": {"ctrl": {"ev": 0}, "transform": {"processor": "other"}},
    }
    with pytest.raises(ValueError, match="控制"):
        io.eligible(
            [1, 2],
            {1: b, 2: b | {"frame": 2, "shutter": 0.36}},
            table,
            {1: c, 2: other},
        )


def inspection(folder):
    img = folder / "239-heat.png"
    Image.new("RGB", (6, 6), "black").save(img)
    data = {
        "schema": "ft.surface.1",
        "signed_off": False,
        "replaced": False,
        "observations": [
            {
                "pair": [239, 240],
                "state": "inspect",
                "images": {"heat": [img.name, sha(img)]},
            }
        ],
        "prefix": 240,
        "budget": {},
    }
    (folder / "inspection.json").write_text(json.dumps(data))
    return digest(data), img


def test_v1147_inventory(tmp_path):
    """逐图复开回执与孤立额外文件检查|加塞无关帧后拒绝复开|跨盘交接"""
    pin, _ = inspection(tmp_path)
    assert io.verify(tmp_path, pin)["prefix"] == 240
    (tmp_path / "new.png").touch()
    with pytest.raises(ValueError):
        io.verify(tmp_path, pin)


def test_v1148_changed_frame(tmp_path):
    """拦截图片内容替换和错误回执|同名不同图及摘要不符均拒绝|签发人核实"""
    pin, path = inspection(tmp_path)
    with pytest.raises(ValueError):
        io.verify(tmp_path, "f" * 64)
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        io.verify(tmp_path, pin)


def test_v1149_portable(tmp_path):
    """离线对照页内嵌经核对图像并转义文本|检查内联、禁止外部脚本及文件跳转|触屏滑动和读屏"""
    pin, _ = inspection(tmp_path)
    data = room.data_for(tmp_path, pin, {})
    page = room.html(data | {"x": "</script><bad>"})
    assert (
        "data:image/png;base64," in page
        and "<bad>" not in page
        and 'src="surface.js"' not in page
    )
    with pytest.raises(ValueError):
        room.picture(tmp_path, ("../a.png", "0" * 64))


def test_v1150_provenance():
    """联检页提取分来源指标并排除未经核实的签收声明|只保留指定字段且拒绝输入自签|工程、摄影、客户独立签收"""
    doc = {"signed_off": False, "private": "hidden", "frames": 53}
    assert room.compact(doc, "frames") == {"frames": 53}
    with pytest.raises(ValueError):
        room.compact(doc | {"signed_off": True}, "frames")


def test_bilinear_neighbour_occluded():
    a, b = mesh(), mesh()
    coords = m.reprojection(frame(), frame(2), b)
    coords[0, 0, 0] = 0.49
    assert m.visible(a, b, coords)[0, 0]
    a.labels[0, 1] = 2
    assert not m.visible(a, b, coords)[0, 0]
    a.labels[0, 1] = 0
    a.depth[0, 1] = 1.0
    assert not m.visible(a, b, coords)[0, 0]


@pytest.mark.parametrize("level", [0, 255])
def test_persistent_clipping_against_control(level):
    a, b = gray(level), gray(100)
    r = q.diagnose([frame(), frame(2)], [mesh(), mesh()], [a, a], [b, b])[0]
    assert q.decision(r) == "inspect"
    r = q.diagnose([frame(), frame(2)], [mesh(), mesh()], [a, a], [a, a])[0]
    assert q.decision(r) == "no_trigger"


def test_monitoring_plate_preserves_reference_sampling(tmp_path, monkeypatch):
    src = tmp_path / "0001-0001.mp4"
    src.write_bytes(b"clip")
    clip = (src.name, sha(src), 0, 1)
    seen = []

    def capture(cmd, **kwargs):
        if cmd[0] == "ffprobe":
            info = {
                "streams": [
                    {
                        "width": 3840,
                        "height": 2160,
                        "pix_fmt": "yuv444p10le",
                        "color_space": "bt709",
                        "r_frame_rate": "24/1",
                    }
                ],
                "packets": [{"pts_time": 0, "duration_time": 1 / 24}],
            }
            return io.subprocess.CompletedProcess(cmd, 0, json.dumps(info).encode())
        filt = cmd[cmd.index("-vf") + 1]
        seen.append(filt)
        w, h = (1280, 720) if "scale=1280:720:" in filt else (320, 180)
        return io.subprocess.CompletedProcess(cmd, 0, bytes(w * h * 3))

    monkeypatch.setattr(io.subprocess, "run", capture)
    assert io.frame(tmp_path, clip).shape == (180, 320, 3)
    assert io.frame(tmp_path, clip, hd=True).shape == (720, 1280, 3)
    assert seen[0].replace("320:180", "1280:720") == seen[1]
    src.write_bytes(b"changed")
    with pytest.raises(ValueError):
        io.frame(tmp_path, clip, hd=True)
