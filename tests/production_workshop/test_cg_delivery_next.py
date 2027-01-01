import json
from copy import deepcopy

import pytest

from frametrace import cg_delivery_next as inv
from frametrace import cg_delivery_next_io as io
from tools import cg_delivery_next as cli

DAY = "2027-01-01"


def item(path, role, inputs=None, span=None):
    return {
        "path": path,
        "role": role,
        "span": span,
        "inputs": inputs or [],
        "access": "review",
        "permit": "a" * 64,
        "until": "2027-01-02",
    }


@pytest.fixture
def job(tmp_path):
    tmp = tmp_path.resolve()
    root = tmp / "source"
    root.mkdir()
    plan = {
        "project": "mill",
        "length": 48,
        "fps": [24, 1],
        "items": {
            "master": item("cut.mov", "master", ["one", "two", "voice"], [1, 48]),
            "one": item("1.mp4", "shot", ["rig"], [1, 24]),
            "two": item("2.mp4", "shot", ["rig"], [25, 48]),
            "rig": item("model/磨机.blend", "mesh", ["paint"]),
            "paint": item("mill.png", "texture"),
            "voice": item("voice.wav", "narration", [], [1, 48]),
            "image": item("proof.png", "reference"),
        },
    }
    for key, r in plan["items"].items():
        p = root / r["path"]
        p.parent.mkdir(exist_ok=True)
        p.write_text("paint" if key == "image" else key)
    return root, plan, inv.freeze(root, plan)


def switch(job, field, value, key="one"):
    root, plan, _ = job
    plan["items"][key][field] = value
    return inv.freeze(root, plan)


@pytest.fixture
def release(job, monkeypatch):
    root, plan, doc = job
    monkeypatch.setattr(io, "RESERVE", 0)
    base = root.parent / "base"
    pin = io.pack(root, doc, base)["pin"]
    (root / "1.mp4").write_text("edited")
    current = inv.freeze(root, plan)
    delta = root.parent / "delta"
    d = io.pack(root, current, delta, doc)
    return base, pin, delta, d["pin"], current


def test_v901_manifest(job):
    root, plan, doc = job
    assert doc == inv.freeze(root, plan) and doc["items"]["rig"]["bytes"] == 3
    assert "sha" not in plan["items"]["rig"]
    doc["length"] += 1
    with pytest.raises(ValueError):
        inv.validate(doc)


def test_v902_paths(job):
    _root, _plan, _ = job
    assert inv.logical("工程/磨机.blend") == "工程/磨机.blend"
    for bad in (
        "../x.png",
        "AUX.png",
        "i/CON /x.png",
        "a\\b.png",
        "/tmp/p.png",
        "MILL.PNG",
        "model",
    ):
        with pytest.raises(ValueError):
            switch(job, "path", bad)


def test_v903_source(job):
    root, _, _ = job
    file = root / "mill.png"
    file.unlink()
    file.symlink_to(root / "proof.png")
    with pytest.raises(ValueError):
        inv.stable(root, "mill.png")
    wrong = root / "proof.png"

    class Rewriter:
        def write(self, _):
            wrong.write_text("changed")

    with pytest.raises(ValueError):
        inv.stable(root, "proof.png", Rewriter())


def test_v904_classes(job):
    for name in [
        "settings.json",
        "my/token.txt",
        "api_key.json",
        "cmd.py",
        ".env",
        "pack.sh",
    ]:
        with pytest.raises(ValueError):
            switch(job, "path", name)


def test_v905_dag(job):
    with pytest.raises(ValueError, match="循环"):
        switch(job, "inputs", ["master"])
    with pytest.raises(ValueError, match="缺失"):
        switch(job, "inputs", ["unknown"])


def test_v906_closure(job):
    assert inv.walk(job[2]["items"], ["one"]) == ["one", "paint", "rig"]


def test_v907_lineage(job):
    assert inv.walk(job[2]["items"], ["paint"], True) == [
        "master",
        "one",
        "paint",
        "rig",
        "two",
    ]


def test_v908_layers(job):
    totals = inv.totals(job[-1])
    assert totals["roles"]["shot"] == {"items": 2, "bytes": 6, "frames": 48}


def test_v909_dedup(job):
    assert inv.totals(job[-1])["saved"] == 5 and len(inv.objects(job[-1])) == 6


def test_v910_schedule(job):
    assert inv.layers(job[-1]["items"]) == [
        ["image", "paint", "voice"],
        ["rig"],
        ["one", "two"],
        ["master"],
    ]


def test_v911_clock(job):
    doc = job[1]
    doc["fps"] = [30000, 1001]
    start, end = inv.samples(doc, [1, 48])
    assert start == 0 and end == 76877
    assert (
        sum(b - a for a, b in [inv.samples(doc, [i, i]) for i in range(1, 49)]) == end
    )


def test_v912_coverage(job):
    assert inv.coverage(switch(job, "span", [2, 22]), "shot")["gaps"] == [
        [1, 1],
        [23, 24],
    ]


def test_v913_overlap(job):
    assert not inv.coverage(job[-1], "shot")["overlap"]
    assert inv.coverage(switch(job, "span", [1, 25]), "shot")["overlap"] == [[25, 25]]


def test_v914_windows(job):
    assert inv.select(job[-1], [25, 31], ["shot"]) == ["paint", "rig", "two"]


def test_v915_handles(job):
    assert inv.shot_window(job[-1], [5, 45], 6) == [1, 48]
    assert "one" in inv.select(job[-1], [25, 31], ["shot"], 1)


def test_v916_missing(job):
    root, _, doc = job
    (root / "1.mp4").unlink()
    (root / "mill.png").write_text("size")
    (root / "2.mp4").write_text("one")
    assert inv.inspect(root, doc) == {
        "one": "missing",
        "paint": "size",
        "two": "changed",
    }


def test_v917_moves(job):
    root, _, old = job
    (root / "1.mp4").rename(root / "new.mp4")
    delta = inv.changes(old, switch(job, "path", "new.mp4"))
    assert delta["moved"] == ["one"] and not delta["affected"]


def test_v918_rewire(job):
    delta = inv.changes(job[-1], switch(job, "inputs", ["image"], "rig"))
    assert delta["rewired"] == ["rig"] and "master" in delta["stale"]


def test_v919_invalid(job):
    root, plan, old = job
    (root / "mill.png").write_text("updated")
    delta = inv.changes(old, inv.freeze(root, plan))
    assert delta["stale"] == ["master", "one", "rig", "two"] and delta["reuse"] == [
        "image",
        "voice",
    ]


def test_v920_retired(job):
    root, plan, old = job
    del plan["items"]["image"]
    assert inv.changes(old, inv.freeze(root, plan))["removed"] == ["image"]
    assert (root / "proof.png").exists()


def test_v921_retime(job):
    root, plan, old = job
    plan["fps"] = [25, 1]
    assert inv.changes(old, inv.freeze(root, plan))["reuse"] == [
        "image",
        "paint",
        "rig",
    ]


def test_v922_ranges(job):
    assert inv.ranges([[20, 20], [2, 3], [4, 5], [22, 32]], 48)["used"] == [
        [2, 5],
        [20, 20],
        [22, 32],
    ]
    assert inv.changes(job[-1], switch(job, "span", [4, 24]))["windows"] == [[1, 48]]


def test_v923_credits(job):
    delta = inv.changes(job[-1], switch(job, "permit", "b" * 64))
    assert delta["terms"] == ["one"] and not delta["stale"]


def test_v924_embargo(job):
    blocked = inv.rights(switch(job, "access", "local", "rig"), DAY)
    assert blocked["affected"] == ["master", "one", "rig", "two"]


def test_v925_expiry(job):
    assert not inv.rights(job[-1], "2027-01-02")["affected"]
    assert len(inv.rights(job[-1], "2027-01-03")["affected"]) == 7


def test_v926_exceptions(job):
    blocked = inv.rights(switch(job, "access", "local", "image"), DAY)
    assert blocked["issues"]["paint"] == ["local"] and "rig" in blocked["affected"]


def test_v927_revocation(job):
    doc = job[-1]
    assert inv.rights(doc, DAY, [doc["items"]["voice"]["sha"]])["affected"] == [
        "master",
        "voice",
    ]


def test_v928_evidence(job):
    assert inv.rights(switch(job, "permit", None), DAY)["issues"] == {
        "one": ["missing_permit"]
    }


def test_v929_space(job):
    result = io.space(job[-1], 0)
    assert (
        result["restore_floor"] > result["pack_floor"]
        and result["missing"] == result["restore_floor"]
    )
    assert io.space(job[-1], result["missing"])["fits"]


def test_v930_transfer(job):
    doc = job[-1]
    assert io.transfer(doc, 8, 32, 1000)["seconds"] == inv.totals(doc)["unique"] + 6
    assert io.transfer(doc, 8, 1, 200, doc) == {"chunks": 0, "seconds": 0}


def test_v931_split(job):
    v = io.volumes(job[-1], 4)
    assert len(v["oversize"]) == 3 and all(x["bytes"] <= 4 for x in v["volumes"])


def test_v932_pin(release):
    base, pin, *_ = release
    path = base / "manifest.json"
    value = io.read(path)
    value["parent"] = "a" * 64
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError):
        io.verify(base, pin)


def test_v933_bundle(job, release):
    base, pin, *_ = release
    assert (
        io.verify(base, pin) == job[-1] and len(list((base / "objects").iterdir())) == 6
    )


def test_v934_objectaudit(release):
    base, pin, *_ = release
    first = next((base / "objects").iterdir())
    first.write_bytes(b"!" * first.stat().st_size)
    with pytest.raises(ValueError):
        io.verify(base, pin)


def test_v935_closed(release):
    base, pin, *_ = release
    (base / "forgotten").mkdir()
    with pytest.raises(ValueError):
        io.verify(base, pin)


def test_v936_restore(release):
    base, pin, *_ = release
    dst = base.parent / "restored"
    io.unpack(base, pin, dst)
    (dst / "mill.png").write_bytes(b"edits")
    assert (dst / "proof.png").read_text() == "paint"
    assert (dst / "model/磨机.blend").read_text() == "rig"


def test_v937_overlay(release):
    base, pin, *_ = release
    with pytest.raises(ValueError):
        io.unpack(base, pin, base)
    assert io.verify(base, pin)


def test_v938_delta(job, release):
    _, _, patch, key, new = release
    assert len(list((patch / "objects").iterdir())) == 1
    assert io.verify(patch, key, job[-1]) == new


def test_v939_base(job, release):
    _, _, patch, key, _ = release
    old = deepcopy(job[-1])
    old["items"]["one"]["access"] = "local"
    old["id"] = io.digest({k: v for k, v in old.items() if k != "id"})
    with pytest.raises(ValueError):
        io.verify(patch, key, old)


def test_v940_repair(release):
    base, pin, patch, token, current = release
    dest = base.parent / "merged"
    out = io.apply(base, pin, patch, token, dest)
    base.rename(base.with_name("offline"))
    patch.rename(patch.with_name("unplugged"))
    assert io.verify(dest, out["pin"]) == current


def test_v941_stale(job, release):
    base, _, _, _, current = release
    with pytest.raises(ValueError, match="外审受阻"):
        io.pack(
            job[0], current, base.parent / "bad", job[-1], audience="review", day=DAY
        )
    assert not (base.parent / "bad").exists()


def test_v942_tenant(job):
    root, plan, doc = job
    plan["project"] = "another"
    with pytest.raises(ValueError):
        io.ledger(inv.freeze(root, plan), doc)


def test_v943_roundtrip(release):
    base, pin, *_ = release
    dest = base.parent / "desk"
    io.unpack(base, pin, dest)
    (dest / "voice.wav").write_bytes(b"alter")
    assert inv.inspect(dest, io.verify(base, pin)) == {"voice": "changed"}


def test_v944_revert(release):
    base, pin, patch, token, _ = release
    folder = base.parent
    new = io.apply(base, pin, patch, token, folder / "merged")
    io.unpack(folder / "merged", new["pin"], folder / "edited")
    io.unpack(base, pin, folder / "prior")
    assert (folder / "prior/1.mp4").read_text() == "one"
    assert (folder / "edited/1.mp4").read_text() == "edited"


def test_v945_ledger(job, release):
    table = io.ledger(release[-1], job[-1])
    assert (
        table["send"]["bytes"] == 6
        and table["retired"]["bytes"] == 3
        and table["reuse"]["count"] == 5
    )


def test_v946_recovery(job, release):
    base, pin, patch, token, _ = release
    other = base.parent / "donor"
    key = io.apply(base, pin, patch, token, other)["pin"]
    (base / "objects" / job[-1]["items"]["voice"]["sha"]).unlink()
    saved = io.rescue(base, pin, other, key, base.parent / "repaired")
    assert saved["pin"] == pin and saved["repaired"] == 1
    (base / "objects" / job[-1]["items"]["one"]["sha"]).unlink()
    with pytest.raises(ValueError, match="供体"):
        io.rescue(base, pin, other, key, base.parent / "failed")


def test_v947_preflight(job):
    root, _, old = job
    new = switch(job, "span", [10, 24])
    (root / "proof.png").unlink()
    result = io.review(root, new, "2027-02-01", ["shot"], old)
    assert (
        result["blockers"] == ["files", "rights", "gaps", "stale"]
        and not result["signed_off"]
    )


def test_v948_snapshot(job):
    data = json.dumps(io.summary(job[-1]), ensure_ascii=False)
    assert str(job[0]) not in data and "mill" not in data and "磨机" not in data


def test_v949_handover(job):
    expected = io.summary(job[-1])
    assert io.compare(expected, expected) == {"matched": True, "signed_off": False}
    with pytest.raises(ValueError):
        io.compare(expected | {"length": 24}, expected)


def test_v950_pipeline(job, monkeypatch, capsys):
    root, plan, _doc = job
    folder = root.parent
    monkeypatch.setattr(cli, "checked_volume", lambda: None)

    def run(*args):
        assert not cli.main([str(x) for x in args])
        return json.loads(capsys.readouterr().out)

    io.write(folder / "plan", plan)
    for name in ("old", "edit"):
        if name == "edit":
            (root / "voice.wav").write_bytes(b"new take")
        run("freeze", root, folder / "plan", folder / name)
    (root / "voice.wav").write_text("voice")
    first = run("pack", root, folder / "old", folder / "full")
    (root / "voice.wav").write_bytes(b"new take")
    delta = run(
        "pack", root, folder / "edit", folder / "patch", "--base", folder / "old"
    )
    assert delta["sent"] == 1
    merged = run(
        "apply",
        folder / "full",
        folder / "patch",
        folder / "rebuilt",
        "--pin",
        first["pin"],
        "--other-pin",
        delta["pin"],
    )
    run("restore", folder / "rebuilt", folder / "studio", "--pin", merged["pin"])
    assert not run("check-source", folder / "studio", folder / "edit")
    assert run("diff", folder / "edit", "--base", folder / "old")["stale"] == ["master"]


def test_renamed_stale_product(job):
    root, plan, old = job
    (root / "1.mp4").write_text("revised")
    plan["items"]["copy"] = plan["items"].pop("master")
    delta = io.review(root, inv.freeze(root, plan), DAY, before=old)
    assert delta["blockers"] == ["stale"] and delta["changes"]["stale"] == ["copy"]


def test_provenance_alias_closure(job):
    root, plan, _ = job
    (root / "proof.png").write_text("rig")
    plan["items"]["voice"]["inputs"] = ["image"]
    assert set(
        inv.rights(switch(job, "access", "local", "paint"), DAY)["affected"]
    ) == set(plan["items"])


def test_grant_requires_fresh_evidence(job):
    root, plan, doc = job
    assert not io.review(root, doc, DAY)["history_compared"]
    old = switch(job, "access", "local", "voice")
    assert (
        "permit_scope"
        in io.review(root, doc, DAY, before=old)["terms"]["issues"]["voice"]
    )
    plan["items"]["voice"]["access"] = "review"
    assert not io.review(
        root, switch(job, "permit", "b" * 64, "voice"), DAY, before=old
    )["blockers"]
    assert (
        "rights"
        in io.review(root, switch(job, "until", None, "one"), DAY, before=doc)[
            "blockers"
        ]
    )


def test_cannot_restore_inside_source(release):
    base, pin, delta, key, _ = release
    for func, args, dest in [
        (io.unpack, (base, pin), base),
        (io.apply, (base, pin, delta, key), delta),
        (io.rescue, (base, pin, base, pin), base),
    ]:
        with pytest.raises(ValueError, match="原包"):
            func(*args, dest / "nested")
    io.verify(delta, key, io.verify(base, pin))
