"""Guard the proposed process split without launching a renderer or editing the queue."""

import pytest

from frametrace.fusion import CUTS, LENGTH
from tools.cg_boundary import configuration, decode, isolate, local_drop, measure, write


def test_isolate_cut_edges():
    assert isolate([238, 239, 240]) == [[238, 239], [240]]
    assert isolate(range(239, 244)) == [[239], [240], [241], [242, 243]]
    assert isolate([1438, 1439, 1440]) == [[1438, 1439, 1440]]
    groups = isolate(range(1, LENGTH + 1))
    assert [i for g in groups for i in g] == list(range(1, LENGTH + 1))
    for group in groups:
        assert len({f in CUTS or f + 1 in CUTS for f in group}) == 1
        if group[0] in CUTS or group[0] + 1 in CUTS:
            assert len(group) == 1


@pytest.mark.parametrize(
    "invalid", [[], [0], [True], [1441], [239, 239], [240, 239], [238, 240]]
)
def test_reject_bad_split(invalid):
    with pytest.raises(ValueError):
        isolate(invalid)


def test_controlled_difference():
    warm, a = configuration("warm")
    cold, b = configuration("cold")
    end, c = configuration("end")
    single, d = configuration("isolated")
    assert warm and not cold and a == b
    assert end and a[:2] == c[:2] and c[-1][-1] == "END"
    assert not single and d[0][1:] == a[-1][1:] and d[1][1:] == c[-1][1:]
    with pytest.raises(ValueError):
        configuration("gpu")


def test_drop_is_local():
    gray = bytearray([128]) * (320 * 180)
    before = measure(gray)
    for y in range(43, 108):
        gray[y * 320 + 90 : y * 320 + 231] = bytes(141)
    after = measure(gray)
    assert after["barrel"] == 0 and after["sides"] == 128
    assert local_drop(before, after)
    assert not local_drop(before, measure(bytes(320 * 180)))
    assert not local_drop(after, before)
    with pytest.raises(ValueError):
        measure(gray[:-1])


def test_do_not_overwrite_or_decode_wrong_sources(tmp_path):
    record = tmp_path / "note.json"
    write(record, {"signed_off": False})
    with pytest.raises(FileExistsError):
        write(record, {})
    with pytest.raises(ValueError):
        decode(record, "0" * 64, 1)


def test_bounded_gallery():
    from tools.cg_boundary import gallery

    data = {
        k: [{"barrel": 113, "sides": 80} for _ in range(3)]
        for k in ("warm", "cold", "end", "original")
    }
    data["warm"][-1]["barrel"] = 10
    report = {"schema": "ft.boundary.1", "luma_8bit": data, "signed_off": False}
    page = gallery(report)
    assert page.count(b"<img ") == 6 and page.count(b'class="s1"') == 1
    assert b"<script" not in page and b"https:" not in page
    with pytest.raises(ValueError):
        gallery(report | {"signed_off": True})
