"""Data-only handoff audit. Caller authenticates the manifest against the source run.

No filesystem reads, ZIP extraction or Blender execution. A strong edge requires a
declared digest. A packed name is scoped to its owning file and is not an external
resource. Weak references are descriptive and never used for implicit recovery.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable

_DEVICE = re.compile(r"con|nul|prn|aux|com[0-9]|lpt[0-9]", re.IGNORECASE)
_SEGMENT = re.compile(r"[\w][\w .()\-]*")
_LIMIT = 2000  # plant_archive graph limit


def portable_path(name: str) -> str:
    """Reject ambiguous or nonportable names instead of normalizing or remapping them."""
    if (
        type(name) is not str
        or not 0 < len(name) <= 240
        or unicodedata.normalize("NFKC", name) != name
    ):
        raise ValueError("资源路径须为规范相对路径")
    for part in name.split("/"):
        if (
            not _SEGMENT.fullmatch(part)
            or part.endswith((".", " "))
            or _DEVICE.fullmatch(part.partition(".")[0].rstrip())
        ):
            raise ValueError("资源路径包含保留名、非便携字符或非法目录")
    if len(name.encode("utf-8")) > 240:
        raise ValueError("资源路径超过 240 字节")
    return name


def validate_paths(names: Iterable[str]) -> None:
    """Check a namespace, including clashes between a file and a directory prefix."""
    if type(names) in (str, bytes) or not isinstance(names, Iterable):
        raise ValueError("请提供路径集合")
    files = set()
    dirs = {}
    for name in names:
        path = portable_path(name)
        key = path.casefold()
        if key in files or key in dirs:
            raise ValueError("资源重名或文件与目录冲突")
        files.add(key)
        for i, char in enumerate(path):
            if char == "/":
                prefix = path[:i]
                folded = prefix.casefold()
                if folded in files or dirs.setdefault(folded, prefix) != prefix:
                    raise ValueError("目录大小写或文件与目录冲突")


def _digests(files):
    if type(files) is not dict or len(files) > _LIMIT:
        raise ValueError("源文件或恢复候选应为最多 2000 项的文件表")
    validate_paths(files)
    if any(type(raw) is not bytes for raw in files.values()):
        raise ValueError("文件内容只接受原始字节")
    return {key: hashlib.sha256(raw).hexdigest() for key, raw in files.items()}


def _read(manifest):
    if type(manifest) is not dict or manifest.keys() != {"root", "assets"}:
        raise ValueError("请提供完整的依赖清单")
    root = portable_path(manifest["root"])
    assets = manifest["assets"]
    if type(assets) is not list or not 1 <= len(assets) <= _LIMIT:
        raise ValueError("工程清单须含 1 至 2000 个资源")
    rows = {}
    for row in assets:
        if type(row) is not dict or row.keys() != {
            "id",
            "sha256",
            "links",
            "weak",
            "embedded",
        }:
            raise ValueError("资源记录字段不符")
        path = portable_path(row["id"])
        if path in rows:
            raise ValueError("资源清单重名")
        if type(row["sha256"]) is not str or not re.fullmatch(
            r"[0-9a-f]{64}", row["sha256"]
        ):
            raise ValueError("每个资源须提供小写 SHA-256 摘要")
        for field in ("links", "weak", "embedded"):
            values = row[field]
            if type(values) is not list or len(values) > 100:
                raise ValueError("每一类引用须为最多 100 项的列表")
            validate_paths(values)
        rows[path] = row
    validate_paths(rows)
    if root not in rows or not root.lower().endswith(".blend"):
        raise ValueError("清单中未声明 Blender 主工程")
    for row in rows.values():
        if any(ref not in rows for ref in row["links"]):
            raise ValueError("强引用缺少资源记录，不能从弱引用或候选文件推断")
    return rows


def _closure(root, rows, verified):
    # Use private short IDs only for the existing advisor's validated graph API.
    # Never use a basename as identity: nested libraries often share filenames.
    from .advisor.plant import plant_archive

    codes = {}

    def code(name):
        return codes.setdefault(name, f"a{len(codes)}")

    graph = [
        {
            "id": code(name),
            **{
                key: [code(v) for v in row[key]]
                for key in ("links", "weak", "embedded")
            },
        }
        for name, row in rows.items()
    ]
    reach = plant_archive(
        {"root": code(root), "assets": graph, "verified": [code(v) for v in verified]}
    )
    names = {value: key for key, value in codes.items()}
    return {
        "packed": sorted([names[p], names[k]] for p, k in reach["packed"]),
        **{
            key: sorted(names[k] for k in reach[key])
            for key in ("unreachable", "weak_only", "missing")
        },
    }


def _matches(rows, broken, candidates, weak_only):
    requested = Counter(rows[name]["sha256"] for name in broken)
    by_digest = defaultdict(list)
    for source, digest in sorted(candidates.items()):
        if digest in requested:
            by_digest[digest].append(source)

    found, conflicts = [], []
    weak = {name.casefold() for name in weak_only}
    for name in sorted(broken):
        digest = rows[name]["sha256"]
        sources = by_digest[digest]
        if not sources:
            continue
        if len(sources) > 1 or requested[digest] > 1:
            reason = "ambiguous"
        elif sources[0].casefold() in weak:
            reason = "weak_only"
        else:
            found.append({"id": name, "source": sources[0], "sha256": digest})
            continue
        conflicts.append(
            {
                "id": name,
                "reason": reason,
                "candidates": sources[:20],
                "count": len(sources),
            }
        )
    return found, conflicts


def audit(
    manifest: dict, files: dict[str, bytes], candidates: dict[str, bytes] | None = None
) -> dict:
    """Inspect original bytes only. Supplying candidates cannot change the verdict."""
    rows = _read(manifest)
    present = _digests(files)
    staged = _digests({} if candidates is None else candidates)
    verified = {k for k, row in rows.items() if present.get(k) == row["sha256"]}
    graph = _closure(manifest["root"], rows, verified)
    required = rows.keys() - set(graph["unreachable"])
    broken = set(graph["missing"])
    unexpected = present.keys() - rows.keys()
    # Optional resources need not be shipped, but a supplied file may not silently
    # contradict a declared digest, even outside the strong dependency closure.
    missing = broken - present.keys()
    mismatch = (rows.keys() & present.keys()) - verified
    parents = defaultdict(list)
    for name in sorted(required):
        for link in rows[name]["links"]:
            parents[link].append(name)
    issues = []
    for reason, paths in (
        ("missing", missing),
        ("mismatch", mismatch),
        ("unexpected", unexpected),
    ):
        for path in sorted(paths):
            issues.append(
                {
                    "id": path,
                    "reason": reason,
                    "parents": parents[path],
                    "expected_sha256": rows.get(path, {}).get("sha256"),
                    "actual_sha256": present.get(path),
                }
            )
    recoverable, conflicts = _matches(rows, broken, staged, graph["weak_only"])
    return {
        **graph,
        "state": "blocked" if issues else "review",
        "ok": not issues,
        "independent_acceptance": False,
        "manufacturing_approved": False,
        "required": sorted(required),
        "verified": sorted(verified),
        "missing": sorted(missing),
        "mismatch": sorted(mismatch),
        "unexpected": sorted(unexpected),
        "issues": issues,
        "recoverable": recoverable,
        "conflicts": conflicts,
        "can_recover": bool(issues) and len(recoverable) == len(issues),
    }


def recover(
    manifest: dict, files: dict[str, bytes], candidates: dict[str, bytes]
) -> dict[str, bytes]:
    """Resolve only an explicitly supplied, complete, unambiguous set; verify again."""
    report = audit(manifest, files, candidates)
    if not report["can_recover"]:
        raise ValueError("请先确认缺件和唯一的摘要匹配，不能部分修复或静默替换")
    repaired = files.copy()
    for row in report["recoverable"]:
        repaired[row["id"]] = candidates[row["source"]]
    if not audit(manifest, repaired)["ok"]:
        raise ValueError("修复后复核未通过，请保留旧包")
    return repaired
