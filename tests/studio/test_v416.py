import pytest
from frametrace.studio_ops import v416 as m


def test_player(tmp_path):
    html = m.player("<a>", [(0, "<script>")], 24)
    assert (
        "&lt;script&gt;" in html
        and "&lt;a&gt;" in html
        and "main.onseeked" in html
        and "clip.onerror" in html
    )
    p = tmp_path / "bad.mp4"
    p.write_bytes(b"junk")
    with pytest.raises(ValueError):
        m.inspect(p)
