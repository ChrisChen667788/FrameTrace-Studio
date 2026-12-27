import pytest
from frametrace.studio_ops.n008 import *


def test_n008(dbctx):
    c = dbctx
    d = defaults(SPEC)
    from frametrace.changes8 import issue, finish
    from concurrent.futures import ThreadPoolExecutor

    def confirm(x):
        try:
            return finish(c.store, c.pid, x[0], x[1], "accept")
        except ValueError:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        for v in range(1, 51):
            tokens = [
                issue(
                    c.store,
                    c.pid,
                    v,
                    c.project.model_copy(update=dict(title=f"第{v}次{j}")),
                )["token"]
                for j in [1, 2]
            ]
            assert sorted(
                x for x in pool.map(confirm, [(v, t) for t in tokens * 2]) if x
            ) == [v + 1]
    assert c.store.read(c.pid)[0] == 51
    assert len(run(c, d)["rows"]) == 100
