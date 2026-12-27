import pytest
from PIL import Image
from frametrace.production import defaults
from frametrace.projects import sample
from frametrace.studio_ops import n045, n046, n049, n050, n053, n073, n074, x401, x402


def doc(ctx):
    return n045.build(
        ctx, defaults(n045.SPEC) | dict(brief="第一镜。第二镜。第三镜。", seconds=4)
    )


def cmd(action, id="C001", **kw):
    return dict(action=action, id=id, **kw)


def test_hundred_cuts(fake_ctx):
    src = n045.build(
        fake_ctx,
        defaults(n045.SPEC)
        | dict(brief="".join(f"第{i + 1}项。" for i in range(100)), seconds=4),
    )
    moved = n046.edit(
        src,
        [cmd("移动", f"C{i + 1:03}", position=1) for i in range(100)]
        + [cmd("轨锁", "C001", track="知识", state=True)],
    )
    assert [c["claim"] for c in moved["cuts"]] == [
        c["claim"] for c in reversed(src["cuts"])
    ]
    assert len({c["chapter"] for c in moved["cuts"]}) == 100
    assert moved["voices"] == src["voices"] and moved["cuts"][-1]["locks"] == ["知识"]


@pytest.mark.parametrize("t", n046.TRACKS)
def test_lock_and_unlock(fake_ctx, t):
    orig = doc(fake_ctx)
    lock = cmd("轨锁", "C002", track=t, state=True)
    note = cmd("批注", "C002", track=t, note="复核")
    for bad in [note, cmd("插镜"), cmd("删除"), cmd("转场", kind="推移", frames=6)]:
        with pytest.raises(ValueError):
            n046.edit(orig, [lock, bad])
    other = cmd("批注", "C002", track="知识" if t != "知识" else "对象", note="其他层")
    changed = n046.edit(
        orig, [lock, other, lock | dict(state=False), note, cmd("插镜")]
    )
    assert changed["cuts"][2]["memo"][t] == "复核"
    assert len(changed["cuts"]) == 4 and len(orig["cuts"]) == 3


@pytest.mark.parametrize("kind", n046.TRANSITIONS[1:])
def test_overlap(fake_ctx, kind):
    source = doc(fake_ctx)
    a = n046.edit(source, [cmd("转场", kind=kind, frames=10)])
    assert a["frames"] - a["programFrames"] == 10
    assert a["cuts"][1]["programSample"] == (a["cuts"][0]["frames"] - 10) * 2000
    blue, red = (Image.new("RGB", (100, 60), c) for c in ("blue", "red"))
    assert x401.composite(blue, red, kind, 0.4).tobytes() != blue.tobytes()
    bad = cmd("转场", kind=kind, frames=48)
    with pytest.raises(ValueError):
        n046.edit(source, [bad, bad | dict(id="C002")])


def test_complex_handles(fake_ctx):
    a = cmd(
        "关键帧",
        channel="zoom",
        frame=0,
        value=1,
        ease="贝塞尔",
        handles=[0.25, 0, 0.75, 1],
    )
    b = n046.edit(doc(fake_ctx), [a, a | dict(frame=50, value=2)])
    points = b["cuts"][0]["keys"]["zoom"]
    assert n046.curve(points, 25, 1) == pytest.approx(1.5, abs=1e-5)
    assert n046.curve(points, 50, 1) == 2
    with pytest.raises(ValueError):
        n046.edit(doc(fake_ctx), [a | dict(handles=[1, 0, 0, 1])])
    with pytest.raises(ValueError):
        n046.edit(doc(fake_ctx), [a | dict(frame=-1)])
    with pytest.raises(ValueError):
        n046.edit(doc(fake_ctx), [a | dict(value=4)])


def test_retake_check():
    r = x402.check_audio(bytes(3000), b"\xff\x7f" * 3000, bytes(3000))
    assert r["jump"] == 32767 and len(r["warnings"]) == 3


def test_cut_aware_camera(fake_ctx):
    p = fake_ctx.project.params
    keys = [n053.KEYS[0], n053.KEYS[-1] | dict(frame=1)]
    rig = n053.make(p, keys, "匀速")
    assert len(n053.continuity(rig, 3, 3)) == 1
    rig = n053.make(p, [keys[0], keys[1] | dict(cut=True)], "匀速")
    assert not n053.continuity(rig, 3, 3)


def test_non_full_sensor(fake_ctx):
    p = fake_ctx.project.params
    rig = n053.make(p, n053.KEYS, "匀速")
    ex = n073.exchange(rig, defaults(n073.SPEC) | dict(sensor=24, shift=[12, -55, 30]))
    rows = n074.compare(rig, ex, 1920, 1)
    assert len(rows) == 1728 and max(r["error"] for r in rows) < 1e-6
    assert ex["ue_verified"] is False


@pytest.mark.parametrize("kind", ["手写标注", "参数表"])
def test_motion_components(fake_ctx, kind):
    fake_ctx.project = sample("heat")
    doc = n050.compile_overlay(
        fake_ctx, defaults(n050.SPEC) | dict(kind=kind, items=["流量|10", "方向|左"])
    )
    assert n050.draw(doc, 0).tobytes() != n050.draw(doc, 12).tobytes()
    assert doc["evidence"]
    with pytest.raises(ValueError):
        n049.identity(n049.THEME | {"customer": "dummy"})
