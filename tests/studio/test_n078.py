from concurrent.futures import ThreadPoolExecutor
from frametrace.studio_ops.n078 import run
from frametrace.enterprise8.team import provision


def test_n078(dbctx):
    c = dbctx
    with c.store.tx() as db:
        people = [provision(db, c.pid, "A", name, "maker") for name in ("M", "N")]

    def claim(p):
        try:
            return run(
                c,
                dict(
                    tenant="A", job="J", mode="认领", passcard=p, version=0, minutes=1
                ),
            )["data"]["version"]
        except ValueError:
            return 0

    with ThreadPoolExecutor(2) as pool:
        assert sum(pool.map(claim, people)) == 1
    assert not claim(people[0])
