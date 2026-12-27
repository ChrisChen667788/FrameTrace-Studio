import pytest
from frametrace.studio_ops.n001 import *


def test_n001(dbctx):
    c = dbctx
    d = defaults(SPEC)
    assert run(c, d)["data"]["index"] == 8
    assert run(c, d | dict(command="改成六孔"))["data"]["after"] == 6
    assert c.project.params["hole_count"] == 8
    for q in ["第九孔", "选第九孔", "选第二孔然后改成八孔", "改成0孔", "不要选第八孔"]:
        with pytest.raises(ValueError):
            run(c, d | dict(command=q))
