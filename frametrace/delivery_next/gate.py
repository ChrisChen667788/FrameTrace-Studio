"""Completeness checks only. Issuance stays with the independent batch review."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from .. import studio_ops
from ..advisor.catalog import manifest
from ..advisor.recipes import RECIPES
from ..pipeline_registry.guard import digest, need
from ..readiness import GATES
from ..runtime_next.common import fields, name, outcome, vector
from .lineage import checksum


@lru_cache(maxsize=1)
def requirements():
    """Read the installed action and workbench catalogues, not caller-supplied totals."""
    root = Path(studio_ops.__file__).parent
    data = manifest()
    actions = sorted(a["id"] for a in data["actions"])
    tools = sorted(
        i.stem
        for pattern in (
            "v[1-5][01][0-9].py",
            "n[01][0-9][0-9].py",
            "x[1-6][0-9][0-9].py",
        )
        for i in root.glob(pattern)
    )
    roadmap = data["roadmap"]
    versions = [row["target"] for row in roadmap]
    need(
        (len(actions), len(RECIPES), len(versions), len(tools), len(GATES))
        == (60, 10, 100, 232, 12),
        "受控清单数量已变，需重新核对",
    )
    need(
        all(len(set(group)) == len(group) for group in [actions, tools, versions]),
        "清单重复",
    )
    need(
        all(set(row[-1].split()) <= set(actions) for row in RECIPES),
        "流程指向未登记动作",
    )
    need(
        all(
            row["step"] == i
            and row["tests"]
            and row["accept"]
            and row["rollback"]
            and row["negative"]
            for i, row in enumerate(roadmap, 1)
        ),
        "版本回归映射不完整",
    )
    groups = {
        "actions": tuple(actions),
        "flows": tuple(f"R{i:02}" for i in range(1, 11)),
        "tools": tuple(tools),
        "tickets": tuple(f"T{i:03}" for i in range(1, 201)),
        "gates": tuple(sorted(GATES)),
        "metrics": tuple(f"C{i:02}" for i in range(1, 21))
        + tuple(f"H{i:02}" for i in range(1, 9)),
        "devices": ("first", "second"),
        "regression": ("first", "second"),
        "previous_batch": ("receipt", "github", "modelscope", "atomgit"),
        "frozen": (
            "models",
            "orders",
            "billing",
            "judges",
            "samples",
            "dependencies",
            "licenses",
            "privacy",
            "negative_cases",
            "blind_pairs",
        ),
        **{
            key: tuple(versions)
            for key in ("baseline", "increment", "negative", "rollback")
        },
    }
    binding = digest([data["digest"], groups, RECIPES, roadmap, GATES])
    return MappingProxyType(groups), binding


def inspect(d, *, verify=None):
    """A trusted host may verify detached references. JSON cannot supply a verifier."""
    fields(d, "project build catalog records incidents")
    scope = name(d["project"])
    candidate = checksum(d["build"])
    groups, binding = requirements()
    issues = []
    if checksum(d["catalog"]) != binding:
        issues.append("清单版本已变，需重新收集证据")
    seen = set()
    proofs = set()
    claimed = {key: set() for key in groups}
    matched = {key: set() for key in groups}
    failed = {key: set() for key in groups}
    device_ids = set()
    frozen = 0
    for row in vector(d["records"], 1500):
        fields(row, "group item build proof status", ["device"])
        g = row["group"]
        k = row["item"]
        need(g in groups and k in groups[g], "未登记的证据项")
        key = (g, k)
        need(key not in seen, "同一项不能重复提交，先排查历史失败")
        seen.add(key)
        proof = checksum(row["proof"])
        need(proof not in proofs, "请为各项提供独立证据或对应的子记录摘要")
        proofs.add(proof)
        state = row["status"]
        need(
            state in ("reported", "failed", "withdrawn", "pending"),
            "不接受自行填报签收",
        )
        if g == "devices":
            device = name(row["device"]).casefold()
            need(device not in device_ids, "复开记录不是独立设备")
            device_ids.add(device)
        else:
            need("device" not in row, "设备编号只能用于复开项")
        if checksum(row["build"]) != candidate or state != "reported":
            failed[g].add(k)
            continue
        claimed[g].add(k)
        subject = digest([scope, candidate, binding, g, k, row.get("device")])
        if verify is not None and verify(subject, proof) is True:
            matched[g].add(k)
    for incident in vector(d["incidents"], 500):
        fields(incident, "kind proof")
        need(
            incident["kind"]
            in (
                "billing",
                "license",
                "critical",
                "blind",
                "privacy",
                "rollback",
                "safety",
            ),
            "未登记的阻断类型",
        )
        checksum(incident["proof"])
        frozen += 1
    if frozen:
        issues.append("未结硬项禁止以平均分抵消")
    missing = {
        key: [k for k in targets if k not in matched[key]]
        for key, targets in groups.items()
    }
    summary = {
        key: {
            "required": len(targets),
            "reported": len(claimed[key]),
            "failed": len(failed[key]),
            "verified": len(matched[key]),
            "unverified": len(missing[key]),
            "next": missing[key][:3],
        }
        for key, targets in groups.items()
    }
    if any(failed.values()):
        issues.append("存在失败、撤回、待复核或跨构建记录")
    if any(missing.values()) or verify is None:
        issues.append("逐项证据仍需独立核验，保持发行冻结")
    return outcome(
        "商业交付独立复验预检",
        issues,
        coverage=summary,
        catalog=binding,
        unresolved=frozen,
        verified_total=sum(map(len, matched.values())),
        total=sum(map(len, groups.values())),
        release=False,
        published=False,
        next_step="补证" if issues else "提交独立人工发行审查",
    )


def sample():
    return {
        "project": "unit7",
        "build": digest("example-only"),
        "catalog": requirements()[1],
        "records": [],
        "incidents": [],
    }
