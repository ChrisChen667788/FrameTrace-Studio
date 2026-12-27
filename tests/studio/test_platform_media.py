import hashlib, subprocess, io
from PIL import Image
import pytest
from frametrace.enterprise8 import meter, compose
from frametrace.studio_ops import n083, x501, x502, x503
from frametrace.production import defaults
from frametrace.workbench import execute
from frametrace.projects import extract


@pytest.mark.parametrize("i", range(20))
def test_meter_timeouts(dbctx, i):
    args = dict(defaults(n083.SPEC), order=f"order{i}", amount=100)
    n083.run(dbctx, args)
    order = args["order"]
    d = dict(order=order, prompt="仅测试本地请求", title="测试", authorization="case1")
    ctx = dbctx
    common = ctx.store, ctx.pid, ctx.v
    url = []

    def transport(method, path, payload=None):
        assert method == "POST"
        url.append(path)
        if len(url) == i % 3 + 1:
            raise TimeoutError
        return {"id": "sid", "data": [{"id": "msg"}]}

    preview = x502.run(ctx, dict(d, materials=[]))["data"]
    d["approval"] = preview["approval"]
    if i % 3 in [0, 1]:
        with pytest.raises(TimeoutError):
            meter.submit(*common, d, transport)
        with pytest.raises(ValueError):
            meter.submit(*common, d, transport)
    else:
        assert meter.submit(*common, d, transport) == "accepted"
        with pytest.raises(ValueError):
            meter.submit(*common, d, transport)
    assert url.count("/sessions") == 1 and url.count("/sessions/sid/events") <= 1
    if i % 3 != 0:
        count = 0

        def pages(method, path):
            nonlocal count
            count += 1
            if count == 1:
                raise TimeoutError
            assert method == "GET"
            if "&page=two" in path:
                return {"data": []}
            return dict(
                next_page="two",
                data=[
                    dict(
                        type="agent.message",
                        id="evt1",
                        processed_at="2026-01-01T00:00:01Z",
                        content=[] if count == 2 else ["https://example.invalid/clip"],
                    )
                ],
            )

        out = list(meter.watch(*common, order, pages, 3, lambda n: None))
        assert (
            out[0]["history_incomplete"]
            and out[1]["new"] == 1
            and out[2]["changes"] == out[2]["links"] == 1
        )
    cost = dict(
        order=order,
        operator="A",
        proof="doc",
        receipt="R",
        amount=120,
        action="登记或复核",
    )
    x501.run(ctx, cost)
    with pytest.raises(ValueError):
        x501.run(ctx, cost)
    with pytest.raises(ValueError):
        n083.run(ctx, dict(args, action="实付", receipt="wrong"))
    for _ in range(2):
        assert (
            x501.run(ctx, dict(cost, operator="B"))["data"]["summary_data"]["paid"]
            == 120
        )
    summary = x501.run(ctx, dict(cost, action="判定失败"))["data"]["summary_data"]
    assert (
        summary["failure_cost"] == 120
        and summary["elapsed_count"] == 1
        and summary["pending"] == 0
    )


@pytest.mark.parametrize("i", range(12))
def test_tracking_and_rollback(dbctx, i):
    def file(src, name):
        path = dbctx.root / (name + ".mp4")
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                src + ":size=128x64:duration=1:rate=24",
                "-c:v",
                "libx264",
                str(path),
            ],
            check=True,
        )
        return path.read_bytes()

    source = file("testsrc2=alpha=255", "src")
    candidate = file("color=c=blue", "candidate")
    mask = Image.new("L", (128, 64))
    mask.paste(255, (0, 55, 128, 64))
    buf = io.BytesIO()
    mask.save(buf, format="PNG")
    project = extract("验证", ["机械工位。", "保持原样。"])
    project.shots[0].asset = hashlib.sha256(source).hexdigest() + ".mp4"
    store = dbctx.store
    pid = store.create(project)
    path = store.root / pid / "assets"
    path.mkdir(parents=True)
    (path / project.shots[0].asset).write_bytes(source)
    values = dict(
        shot="S01",
        version="local",
        review="review1",
        channel="synthetic",
        tracks=[
            dict(
                id="point",
                keys=[
                    [0, 0, i, 12, i + 12],
                    [12, 24, 12, 40, 28],
                    [23, 87, i, 101, i + 12],
                ],
            )
        ],
    )
    files = dict(
        source=("a.mp4", source),
        candidate=("b.mp4", candidate),
        mask=("mask.png", buf.getvalue()),
    )
    r = execute(store, pid, 1, "x503", values, files, {"x503": x503})
    info = r["result"]["data"]
    d = dict(rid=r["rid"], approval=info["approval"])
    with pytest.raises(ValueError):
        compose.swap(store, pid, 1, "apply", dict(d, approval="wrong"))
    assert compose.swap(store, pid, 1, "apply", d)["v"] == 2
    assert store.read(pid, 2)[1].shots[1] == project.shots[1]
    assert compose.swap(store, pid, 2, "restore", d)["v"] == 3
    assert store.read(pid, 3)[1] == project


@pytest.mark.parametrize("kind", ["静帧", "配音"])
def test_blind(dbctx, kind):
    from frametrace.studio_ops import x504, x505
    import zipfile

    ctx = dbctx
    import copy

    d = copy.deepcopy(defaults(x504.SPEC))
    d.update(consent=True, brief="同一项目", kind=kind)
    for i, r in enumerate(d["sources"]):
        r.update(provider="anbieter" + str(i), version="v1", license="auth")
        if kind == "静帧":
            buf = io.BytesIO()
            Image.new("RGB", (128, 96), (64 * i, 0, 128)).save(buf, "PNG")
            b = buf.getvalue()
        else:
            f = ctx.root / f"sample{i}.wav"
            subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    f"sine=f={550 + i * 80}:duration=0.3",
                    "-f",
                    "wav",
                    str(f),
                ]
            )
            b = f.read_bytes()
        d["ab"[i]] = b
    r = x504.run(ctx, d)
    assert b"anbieter" not in (ctx.out / "blind.zip").read_bytes()
    with zipfile.ZipFile(ctx.out / "blind.zip") as z:
        assert len(z.namelist()) == 3
    ctx.latest = lambda key: r
    votes = defaults(x505.SPEC)
    votes.update(lock=r["data"]["lock"])
    votes["votes"] = [dict(v, primary=4, secondary=3) for v in votes["votes"]]
    assert len(x505.run(ctx, votes)["rows"]) == 2
    with pytest.raises(ValueError):
        x505.run(ctx, dict(votes, lock="bad"))
