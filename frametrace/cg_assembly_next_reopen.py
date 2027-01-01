"""Transactional edits and snapshot restore. No executable caches, no mutable HEAD."""

import json
import math
import os
import re
from copy import deepcopy

from .cg_assembly_next import Scene, compose, inverse
from .cg_gate import unique
from .industrial_review.common import digest, fields, ident, items, need


def _hash(s):
    need(isinstance(s, str) and re.fullmatch("[a-f0-9]{64}", s), "无效快照地址")
    return s


def _load(path):
    need(
        not path.is_symlink()
        and path.is_file()
        and 0 < path.stat().st_size <= 16 * 1024**2,
        "快照缺项、异常链接或过大",
    )
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def _persist(path, doc):
    with path.open("x", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())


def edit(scene, request):
    fields(request, "base revision operations")
    need(request["base"] == scene.pin == digest(scene.data), "基线版本过期")
    revision = ident(request["revision"])
    need(revision != scene.revision, "新旧修订号相同")
    doc = deepcopy(scene.data)
    nodes = {n["id"]: n for n in doc["nodes"]}
    parts = {p["id"]: p for p in doc["parts"]}
    visited = set()
    # All edits refer to the original snapshot. Overlapping writes are rejected.
    for op in items(request["operations"], 1024):
        action = op["op"]
        name = ident(op["id"])
        if action == "part":
            fields(op, "op id replacement")
            need(name in parts and op["replacement"]["id"] == name, "替换型号错误")
            affected = {("parts", name)}
            parts[name] = deepcopy(op["replacement"])
        else:
            need(name in nodes and name in scene.nodes, "源节点不存在或已被删除")
            affected = {("nodes", name)}
            if action == "move":
                fields(op, "op id local")
                nodes[name]["local"] = deepcopy(op["local"])
            elif action == "reparent":
                fields(op, "op id parent")
                target = ident(op["parent"])
                need(
                    target in scene.nodes
                    and target not in scene.branch(name)
                    and name != scene.order[0],
                    "不能挂到自身后代或替换根",
                )
                nodes[name].update(
                    parent=target,
                    local=compose(
                        inverse(scene.matrices[target]), scene.matrices[name]
                    ),
                )
            elif action == "clone":
                fields(op, "op id parent prefix local")
                parent = ident(op["parent"])
                prefix = ident(op["prefix"])
                need(
                    parent in scene.nodes and parent not in scene.bodies, "目标非装配组"
                )
                group = scene.branch(name)
                need(len(nodes) + len(group) <= 20000, "复制将超出实例限额")
                for source in group:
                    new = ident(prefix + "_" + source)
                    need(new not in nodes and new not in scene.nodes, "复制实例号冲突")
                    n = deepcopy(scene.nodes[source])
                    if source == name:
                        n.update(parent=parent, local=deepcopy(op["local"]))
                    else:
                        n["parent"] = prefix + "_" + n["parent"]
                    n["id"] = new
                    nodes[new] = n
                affected = set()
            elif action == "remove":
                fields(op, "op id")
                need(name != scene.order[0], "不能删除总装根")
                affected = {("nodes", i) for i in scene.branch(name)}
            else:
                raise ValueError("未知编辑")
        need(not visited & affected, "同一事务重复改写")
        visited.update(affected)
        if action == "remove":
            for _, k in affected:
                del nodes[k]
    doc.update(
        nodes=list(nodes.values()), parts=list(parts.values()), revision=revision
    )
    new = Scene(doc, scene)
    for op in request["operations"]:
        if op["op"] == "reparent":
            old, now = scene.matrices[op["id"]], new.matrices[op["id"]]
            need(
                all(
                    abs(x - y) <= 1e-6
                    for a, b in zip(old, now, strict=True)
                    for x, y in zip(a, b, strict=True)
                ),
                "目标父项移动导致世界坐标变化",
            )
    return new


def delta(before, after):
    need(before.name == after.name, "跨工程不可比")
    a, b = before.nodes.keys(), after.nodes.keys()
    common = a & b
    return {
        "base": before.pin,
        "next": after.pin,
        "added": sorted(b - a),
        "removed": sorted(a - b),
        "edited": sorted(n for n in common if before.nodes[n] != after.nodes[n]),
        "dirty": sorted(n for n in common if before.keys[n] != after.keys[n]),
        "moved": {
            n: math.dist(before.bodies[n].center, after.bodies[n].center)
            for n in before.bodies.keys() & after.bodies.keys()
            if before.bodies[n].center != after.bodies[n].center
        },
        "part_changes": sorted(
            n
            for n in before.parts.keys() | after.parts.keys()
            if before.parts.get(n) != after.parts.get(n)
        ),
    }


def freeze(folder, scene):
    """64-row immutable blocks; a failure before the manifest is not a snapshot."""
    need(scene.pin == digest(scene.data), "待存快照被直接改写")
    need(not folder.is_symlink(), "禁止目录链接")
    folder.mkdir(exist_ok=True)
    manifest = {
        "schema": "ft.assembly.1",
        "assembly": scene.name,
        "revision": scene.revision,
        "pin": scene.pin,
    }
    stats = {"created": 0, "reused": 0}
    for field in ("parts", "nodes"):
        seq = scene.data[field]
        blocks = []
        for i in range(0, len(seq), 64):
            block = seq[i : i + 64]
            pin = digest(block)
            path = folder / f"{pin}.block"
            if path.exists():
                need(digest(_load(path)) == pin, "同名块内容不符")
                stats["reused"] += 1
            else:
                _persist(path, block)
                need(digest(_load(path)) == pin, "新块回读失败")
                stats["created"] += 1
            blocks.append(pin)
        manifest[field] = blocks
    path = folder / f"{scene.pin}.snapshot"
    if path.exists():
        need(_load(path) == manifest, "同名快照已存在且内容不同")
    else:
        _persist(path, manifest)
    need(_load(path) == manifest, "快照回读失败")
    return {**stats, "pin": scene.pin}


def restore(folder, pin):
    need(not folder.is_symlink(), "禁止快照目录链接")
    manifest = _load(folder / f"{_hash(pin)}.snapshot")
    fields(manifest, "schema assembly revision pin parts nodes")
    need(manifest["pin"] == pin and manifest["schema"] == "ft.assembly.1", "快照不匹配")
    data = {k: manifest[k] for k in ("assembly", "revision")}
    remaining = 64 * 1024**2
    for field in ("parts", "nodes"):
        rows = []
        for key in items(manifest[field], 313):
            path = folder / f"{_hash(key)}.block"
            need(path.is_file() and not path.is_symlink(), "块缺失或链接")
            remaining -= path.stat().st_size
            need(remaining >= 0, "读取预算不足")
            block = items(_load(path), 64)
            need(digest(block) == key, "块摘要不符")
            rows.extend(block)
        data[field] = rows
    need(digest(data) == pin, "快照内容或顺序被改写")
    return Scene(data)


def rollback(current, folder, pin, revision):
    target = restore(folder, pin)
    need(
        target.name == current.name
        and target.pin != current.pin
        and ident(revision) not in (target.revision, current.revision),
        "回退对象错误",
    )
    return Scene(target.data | {"revision": revision}, current)


def merge(base, left, right, revision):
    """Three-way by stable record ID, fail closed on overlapping field edits."""
    need(
        base.name == left.name == right.name
        and ident(revision) not in {base.revision, left.revision, right.revision},
        "合并修订无效",
    )
    document = {"assembly": base.name, "revision": revision}
    for field in ("parts", "nodes"):
        a, b, c = (
            {x["id"]: x for x in scene.data[field]} for scene in (base, left, right)
        )
        output = []
        for key in sorted(a.keys() | b.keys() | c.keys()):
            original, x, y = a.get(key), b.get(key), c.get(key)
            need(x == y or x == original or y == original, f"冲突 {field}/{key}")
            chosen = x if y == original else y
            if chosen is not None:
                output.append(chosen)
        document[field] = output
    return Scene(document, base)


def rebind(before, after, selected):
    """Preserve stable selections; never silently reassign a disappearing instance."""
    need(before.name == after.name and selected in before.bodies, "原选择无效")
    if selected not in after.bodies:
        return {"state": "removed", "selected": None}
    old, new = (scene.parts[scene.nodes[selected]["part"]] for scene in (before, after))
    if old != new:
        return {"state": "revision_changed", "selected": None}
    return {
        "state": "unchanged"
        if before.keys[selected] == after.keys[selected]
        else "relocated",
        "selected": selected,
        "world": after.bodies[selected].center,
    }
