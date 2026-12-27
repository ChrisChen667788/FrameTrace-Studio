from array import array
from types import SimpleNamespace
import pytest
from PIL import Image

from frametrace.cinema_audio import analyze
from frametrace.cinema_ink import draw_ink
from frametrace.cinema_text import reading
from frametrace.production import defaults
from frametrace.projects import sample
from frametrace.studio_ops import n045, n046, n050, n051, x402


def pcm(*v):
    return array("h", v).tobytes()


def ink():
    return dict(
        start=3,
        duration=3,
        color="#88E5D3",
        width=6,
        points=[[100, 100], [200, 200], [300, 100], [400, 200]],
    )


def test_ink_edit_render_and_remove(fake_ctx):
    base = n045.build(fake_ctx, defaults(n045.SPEC) | dict(brief="示意图。"))
    op = dict(id="C001", action="手绘", stroke=ink())
    show = n046.edit(base, [op])
    strokes = show["cuts"][0]["ink"]
    assert "ink" not in base["cuts"][0] and strokes == [ink()]
    canvas = Image.new("RGB", (640, 360))
    assert draw_ink(canvas, strokes, 2).getbbox() is None
    assert (
        draw_ink(canvas, strokes, 3).getbbox()[2]
        < draw_ink(canvas, strokes, 5).getbbox()[2]
    )
    assert canvas.getbbox() is None
    assert not n046.edit(base, [op, op | dict(stroke=None)])["cuts"][0]["ink"]
    with pytest.raises(ValueError, match="对象轨"):
        n046.edit(base, [dict(action="轨锁", track="对象", state=True, id="C001"), op])
    with pytest.raises(ValueError, match="笔迹"):
        n046.edit(base, [op, dict(action="拆镜", frame=10, id="C001")])


@pytest.mark.parametrize(
    "bad",
    [
        dict(duration=0),
        dict(color="#abc"),
        dict(start=-1),
        dict(points=[[0, 0], [1280, 719]]),
        dict(width=1.5),
    ],
)
def test_ink_invalid(fake_ctx, bad):
    doc = n045.build(fake_ctx, defaults(n045.SPEC) | dict(brief="示意图。"))
    with pytest.raises(ValueError):
        n046.edit(doc, [dict(id="C001", action="手绘", stroke=ink() | bad)])


def test_motion_and_profile(fake_ctx):
    fake_ctx.project = sample("heat")
    o = n050.compile_overlay(
        fake_ctx, defaults(n050.SPEC) | dict(kind="手写标注", ink=[ink()])
    )
    assert not n050.draw(o, 0).getbbox() and n050.draw(o, 6).getbbox()
    fake_ctx.latest = lambda k: {"data": {"overlay": o}} if k == "n050" else None
    r = n051.run(fake_ctx, defaults(n051.SPEC) | dict(caption="减少热容流\n率", rate=1))
    assert not r["data"]["ready"]
    assert r["data"]["contrast"]["fg"] >= 4.5
    assert r["data"]["reading"]["fast"]
    assert r["data"]["reading"]["wraps"][0]["reason"] == "术语分行 · 热容流率"
    r = n051.run(fake_ctx, defaults(n051.SPEC) | dict(caption="热容流率", rate=20))
    assert r["data"]["ready"]


@pytest.mark.parametrize(
    "caption",
    ["1.2\n摄氏度", "130\nMW", "供能\n。", "大江\n桥", "轴承\n座", "1.\n5毫米"],
)
def test_split_detection(caption):
    r = reading("20千瓦", caption, 24, 4, ["轴承座", "大江桥"])
    assert not r["fast"] and len(r["wraps"]) == 1


def test_sample_accurate_punch():
    a = pcm(*([200] * 20))
    b = pcm(*([-100] * 20))
    data = x402.punch(a, b, [3, 15, 2])
    assert data[:6] == a[:6] and data[30:] == a[30:]
    assert array("h", data[6:30]).tolist() == [100, 0] + [-100] * 8 + [0, 100]
    assert x402.punch(a, b[:20], [3, 15, 0])[20:30] == bytes(10)


@pytest.mark.parametrize(
    "bad",
    [
        [-1, 8, 0],
        [0, 11, 0],
        [1, 6, 3],
        [1, 2, False],
        [0.5, 1, 0],
        [8, 8, 0],
        [0, 2],
        [8, 10, 0],
    ],
)
def test_punch_invalid(bad):
    with pytest.raises(ValueError):
        x402.punch(bytes(20), bytes(14), bad)


def test_locked_voice(monkeypatch):
    import frametrace.studio_ops.n047 as src

    ctx = SimpleNamespace(
        latest=lambda k: True, report=dict(shots=[dict(id="S03", start_frame=100)])
    )
    monkeypatch.setattr(
        src,
        "current",
        lambda *_: dict(
            independent=False,
            cuts=[
                dict(
                    id="C003",
                    locked=False,
                    locks=["旁白"],
                    source="S03",
                    frames=80,
                    offset=10,
                )
            ],
        ),
    )
    with pytest.raises(ValueError, match="受保护"):
        x402.protect(ctx, [dict(id="S03-01", start=109, end=111)], {"S03-01"})
    x402.protect(ctx, [dict(id="S03-01", start=108, end=110)], {"S03-01"})


def test_polarity_noise_and_breath_risk():
    ref = pcm(*([36, -36] * 4800))
    patch = pcm(*([-280, 280] * 4800))
    r = analyze(ref, patch)
    assert r["correlation"] == -1 and len(r["warnings"]) == 4
    assert analyze(bytes(8000), bytes(8000))["correlation"] is None
    assert not analyze(bytes(8000), bytes(8000))["warnings"]


def test_expired_reread_can_audition_original(fake_ctx, monkeypatch):
    from frametrace.studio_ops import x406

    uid = "S01-01"
    line = dict(id=uid, text="测试", samples=2000, first_sample=0, start=0, end=1)

    def available(ctx, d, **kw):
        assert d["choose"] == {}  # no request for expired PCM
        return {"sha256": "sheet"}, [line], [], []

    monkeypatch.setattr(x406, "select", available)
    monkeypatch.setattr(x406, "master", lambda _: bytes(4000))
    monkeypatch.setattr(
        x406, "latest_mix", lambda *_: ("prior", {uid: "expired"}, {uid: [1, 200, 10]})
    )
    data = x406.run(fake_ctx, defaults(x406.SPEC))["data"]
    assert data["unavailable"] == [uid] and not data["choose"] and not data["regions"]
    assert (fake_ctx.out / "original.wav").exists()
    assert not (fake_ctx.out / "candidate.wav").exists()
