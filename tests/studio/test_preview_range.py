"""Permission checks must still run on every internal movie range."""

import os
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from frametrace import egress8
from frametrace.app import create_app
from frametrace.studio_ops import v102


def test_internal_ranges_revalidate_replacements_and_rights(dbctx, monkeypatch):
    c = dbctx
    m = c.root / "movie.mp4"
    m.write_bytes(b"a" * (5 * 1024**2))
    with c.store.tx() as db:
        db.execute(
            "insert into build(pid,v,status,report) values(?,1,'ready','{}')", (c.pid,)
        )
    verified = []
    digest = egress8.digest

    def count(path):
        value = digest(path)
        verified.append(value)
        return value

    monkeypatch.setattr(egress8, "digest", count)
    url = f"/api/files/{c.pid}/1/movie.mp4"
    with TestClient(create_app(c.store.root)) as client:

        def piece(start):
            return client.get(url, headers={"Range": f"bytes={start}-{start + 7}"})

        assert piece(0).content == b"a" * 8
        with ThreadPoolExecutor(max_workers=3) as pool:
            results = list(pool.map(piece, [9, 1024, 1510]))
        assert all(r.status_code == 206 and r.content == b"a" * 8 for r in results)
        identity = egress8._file_identity(m)
        if os.name == "posix" and identity[1] and identity[4] % 1_000_000_000:
            assert len(verified) == 1
        previous = len(verified)
        assert (
            client.get(
                url + "?audience=external", headers={"Range": "bytes=0-7"}
            ).status_code
            == 403
        )
        assert len(verified) == previous + 1
        old = m.stat()
        replacement = m.with_suffix(".new")
        replacement.write_bytes(b"z" * old.st_size)
        os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
        replacement.replace(m)
        assert piece(0).content == b"z" * 8
        assert verified[-1] == digest(m) != verified[0]
        v102.run(c, dict(hash=verified[-1], action="撤回", proof="test"))
        assert piece(8).status_code == 403
