"""Portable, immutable byte packages; no remote service and no implicit approval."""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path

from . import cg_delivery_next as inv
from .cg_field import require
from .cg_render import RESERVE, digest


def ledger(doc, before=None):
    new = inv.objects(inv.validate(doc))
    if before is not None:
        inv.validate(before)
        require(doc["project"] == before["project"], "项目不同")
    old = inv.objects(before) if before else {}
    return {
        k: {"count": len(s), "bytes": sum((new.get(x) or old[x]) for x in s)}
        for k, s in (
            ("send", new.keys() - old.keys()),
            ("reuse", new.keys() & old.keys()),
            ("retired", old.keys() - new.keys()),
        )
    }


def space(doc, free, before=None, reserve=RESERVE):
    require(all(type(v) is int and v >= 0 for v in (free, reserve)), "容量参数无效")
    send = ledger(doc, before)["send"]["bytes"]
    counts = inv.totals(doc)
    # Estimate manifest and filesystem overhead separately from payload bytes.
    margin = 2 * len(encoded(doc)) + 8192 * (len(doc["items"]) + 4)
    pack = send + reserve + margin
    full = (
        pack + (counts["unique"] + margin if before else 0) + counts["bytes"] + margin
    )
    return {
        "payload": send,
        "pack_floor": pack,
        "restore_floor": full,
        "fits": free >= full,
        "missing": max(0, full - free),
    }


def transfer(doc, rate, chunk, overhead_ms, before=None):
    require(
        all(type(n) is int and n > 0 for n in (rate, chunk))
        and type(overhead_ms) is int
        and overhead_ms >= 0,
        "传输参数无效",
    )
    send = ledger(doc, before)["send"]["bytes"]
    old = inv.objects(before) if before else {}
    parts = sum(
        (v + chunk - 1) // chunk for k, v in inv.objects(doc).items() if k not in old
    )
    return {
        "chunks": parts,
        "seconds": (send * 8 / rate) + (parts * overhead_ms / 1000),
    }


def volumes(doc, limit, before=None):
    require(type(limit) is int and limit > 0, "无效卷容量")
    ledger(doc, before)
    old = inv.objects(before) if before else {}
    bins = []
    oversize = []
    for key, size in sorted(inv.objects(doc).items(), key=lambda x: (-x[1], x[0])):
        if key in old:
            continue
        if size > limit:
            oversize.append(key)
            continue
        if not bins or bins[-1]["bytes"] + size > limit:
            bins.append({"bytes": 0, "objects": []})
        bins[-1]["objects"].append(key)
        bins[-1]["bytes"] += size
    return {"volumes": bins, "oversize": oversize}


def review(root, doc, day, roles=(), before=None, revoked=()):
    issues = inv.inspect(root, doc)
    terms = inv.rights(doc, day, revoked, before)
    timeline = {k: inv.coverage(doc, k) for k in roles}
    delta = inv.changes(before, doc) if before is not None else None
    reasons = []
    if issues:
        reasons.append("files")
    if terms["issues"]:
        reasons.append("rights")
    if any(t["gaps"] for t in timeline.values()):
        reasons.append("gaps")
    if any(t["overlap"] for t in timeline.values()):
        reasons.append("overlap")
    if delta and delta["stale"]:
        reasons.append("stale")
    return {
        "id": doc["id"],
        "files": issues,
        "terms": terms,
        "timeline": timeline,
        "changes": delta,
        "history_compared": before is not None,
        "blockers": reasons,
        "human_review_needed": True,
        "signed_off": False,
        "published": False,
    }


def summary(doc):
    inv.validate(doc)
    return {
        "id": doc["id"],
        "fps": list(doc["fps"]),
        "length": doc["length"],
        "sizes": inv.totals(doc),
        "items": len(doc["items"]),
        "signed_off": False,
        "published": False,
    }


def compare(received, expected):
    # Compare to a pinned, independently retained summary, not self-reported trust.
    require(
        digest(received) == digest(expected)
        and expected.get("signed_off") is False
        and expected.get("published") is False,
        "交接范围或版本不一致",
    )
    return {"matched": True, "signed_off": False}


def unique(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "重复字段")
        result[k] = v
    return result


def read(path):
    require(
        path.resolve(strict=True) == path
        and path.is_file()
        and 0 < path.stat().st_size <= 32 * 1024**2,
        "需要本地 JSON 原件",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def encoded(doc):
    return json.dumps(
        doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def write(path, doc):
    data = encoded(doc)
    require(len(data) <= 32 * 1024**2, "清单尺寸超限")
    inv.real_root(path.parent)
    with path.open("xb") as f:
        f.write(data)


def envelope(doc, base=None):
    parent = base["id"] if base else None
    ledger(doc, base)
    return {"schema": "ft.transfer.1", "parent": parent, "snapshot": doc}


def seal_doc(path, expected):
    value = read(path)
    require(
        type(expected) is str
        and re.fullmatch(inv.HASH, expected)
        and digest(value) == expected
        and set(value) == {"schema", "parent", "snapshot"}
        and value["schema"] == "ft.transfer.1",
        "回读与独立包摘要不符",
    )
    inv.validate(value["snapshot"])
    return value


def pins(doc):
    return digest(envelope(doc))


def verify(folder, pin, base=None):
    inv.real_root(folder)
    env = seal_doc(folder / "manifest.json", pin)
    doc = env["snapshot"]
    require(env == envelope(doc, base), "基线摘要不符")
    hashes = inv.objects(doc)
    old = inv.objects(base) if base else {}
    expected = hashes.keys() - old.keys()
    require(
        {p.name for p in folder.iterdir()} == {"manifest.json", "objects"},
        "夹带文件或缺少目录",
    )
    store = inv.real_root(folder / "objects")
    require({p.name for p in store.iterdir()} == expected, "未登记、缺失或多余的对象")
    for h in expected:
        require(
            inv.stable(store, h) == {"sha": h, "bytes": hashes[h]}, "存档内容被更改"
        )
    return doc


@contextmanager
def destination(dest, need):
    """Verify the staging tree before exposing a new folder. Never update in place."""
    parent = inv.real_root(dest.parent)
    require(
        dest.resolve() == dest and not dest.exists() and not dest.is_symlink(),
        "输出目录已占用",
    )
    require(shutil.disk_usage(parent).free >= need, "空间不足，未覆盖历史包")
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        stage = Path(tmp) / "data"
        stage.mkdir(mode=0o700)
        yield stage
        require(not dest.exists() and not dest.is_symlink(), "目标已被占用")
        stage.rename(dest)


def copy(root, rel, dest, expected):
    dest.parent.mkdir(parents=True, exist_ok=True)
    with dest.open("xb") as f:
        meta = inv.stable(root, rel, f)
    require(meta["sha"] == expected, "复制期间内容改变")


def emit(doc, dest, sources, base=None):
    env = envelope(doc, base)
    pinned = digest(env)
    with destination(dest, space(doc, 0, base)["pack_floor"]) as stage:
        (stage / "objects").mkdir()
        for h, (root, name) in sources.items():
            require(re.fullmatch(inv.HASH, h), "对象名异常")
            copy(root, name, stage / "objects" / h, h)
        write(stage / "manifest.json", env)
        verify(stage, pinned, base)
    return {
        "pin": pinned,
        "snapshot": doc["id"],
        "sent": len(sources),
        "signed_off": False,
    }


def pack(
    root, doc, dest, base=None, *, audience="local", day=None, revoked=(), roles=()
):
    require(audience in ("local", "review"), "禁止自动发布")
    inv.validate(doc)
    if audience == "review":
        require(
            not review(root, doc, day, roles, base, revoked)["blockers"], "外审受阻"
        )
    else:
        require(not inv.inspect(root, doc), "缺件、损坏或原件已更改")
    old = inv.objects(base) if base else {}
    return emit(
        doc,
        dest,
        {
            x["sha"]: (root, x["path"])
            for x in doc["items"].values()
            if x["sha"] not in old
        },
        base,
    )


def outside(dest, *inputs):
    target = dest.resolve()
    for source in inputs:
        require(not target.is_relative_to(source.resolve()), "不可写入原包内部")


def unpack(folder, pin, dest):
    outside(dest, folder)
    doc = verify(folder, pin)
    with destination(
        dest, inv.totals(doc)["bytes"] + RESERVE + 8192 * (len(doc["items"]) + 2)
    ) as stage:
        for item in doc["items"].values():
            copy(folder / "objects", item["sha"], stage / item["path"], item["sha"])
        require(not inv.inspect(stage, doc), "还原回读失败")
    return summary(doc)


def apply(folder, base_pin, patch, patch_pin, dest):
    outside(dest, folder, patch)
    base = verify(folder, base_pin)
    doc = verify(patch, patch_pin, base)
    existing = inv.objects(base)
    return emit(
        doc,
        dest,
        {
            h: ((folder if h in existing else patch) / "objects", h)
            for h in inv.objects(doc)
        },
    )


def rescue(folder, pin, donor, donor_pin, dest):
    outside(dest, folder, donor)
    backup = verify(donor, donor_pin)
    env = seal_doc(inv.real_root(folder) / "manifest.json", pin)
    doc = env["snapshot"]
    require(
        env["parent"] is None and doc["project"] == backup["project"],
        "只能从同项目完整包救回",
    )
    recovered = []
    sources = {}
    backup_hashes = inv.objects(backup)
    for h in inv.objects(doc):
        try:
            ok = inv.stable(folder / "objects", h)["sha"] == h
        except (ValueError, OSError):
            ok = False
        if not ok:
            require(h in backup_hashes, "供体没有匹配的原始内容")
            recovered.append(h)
        sources[h] = ((folder if ok else donor) / "objects", h)
    return emit(doc, dest, sources) | {"repaired": len(recovered)}
