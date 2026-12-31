"""Same-line page changes must reach both the editor's script and shot index."""

import json
from types import SimpleNamespace

from frametrace.production import defaults
from frametrace.studio_ops import n045, n047


def test_t095_page_transitions(tmp_path):
    ctx = SimpleNamespace(pid="test", report=None, out=tmp_path)
    brief = (
        "前言。第 7 页 样例设备检查。第 12 页 阀门位置核对。补充说明。\n"
        "未标页。P. 20 " + "补充" * 55 + "！ 第 30 页 结语。"
    )
    first = n045.run(ctx, {**defaults(n045.SPEC), "brief": brief})
    ctx.latest = lambda key: first if key == "n045" else None
    n047.run(ctx, defaults(n047.SPEC))
    index = json.loads((tmp_path / "shot-index.json").read_bytes())
    assert [r["page"] for r in index] == [None, 7, 12, 12, None, 20, 20, 30]
    script = (tmp_path / "script.md").read_text()
    for r, segment in zip(index, script.split("## ")[1:], strict=True):
        assert segment.startswith(r["cut"] + " · ")
        assert r["claim"] in segment
        if r["page"]:
            assert f"第{r['page']}页" in segment
