from frametrace.studio_ops import v412 as m


def test_media_diff():
    a = dict(video=["a", "b", "c"], audio="aa", subtitle="s")
    assert m.diff(a, a)["equal"]
    assert m.diff(a, dict(a, video=["a", "x", "c"]))["first_mismatch"] == 1
    assert not m.diff(a, dict(a, audio="stale"))["equal"]
