"""Execute four offline engineering batches and export a read-only, unsigned review page."""

from __future__ import annotations

import argparse
import ast
import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

from frametrace.cg_board import next_catalog, stage_catalog
from frametrace.cg_field import require
from frametrace.cg_render import checked_volume, digest
from frametrace.fusion import sha

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "client/public/cg"


def bind(rows):
    """Reject ambiguous, duplicated or parameterized test names in the new series."""
    owners = {}
    seen = set()
    for row in rows:
        file, test = row["node"].split("::")
        require(row["node"] not in seen, "同一回归节点不能复用")
        seen.add(row["node"])
        if file not in owners:
            body = ast.parse((ROOT / file).read_text(encoding="utf-8")).body
            owners[file] = [
                n.name
                for n in body
                if isinstance(n, ast.FunctionDef) and not n.decorator_list
            ]
        require(
            owners[file].count(test) == 1 and test.startswith(f"test_v{row['id']}_"),
            "需要独立的顶层测试 " + test,
        )
    return list(owners)


def read_suite(xml, rows):
    tree = ElementTree.parse(xml)
    expected = {r["node"] for r in rows}
    seen = set()
    for case in tree.iter("testcase"):
        node = (
            case.attrib["classname"].replace(".", "/") + ".py::" + case.attrib["name"]
        )
        require(
            node not in seen
            and not any(
                case.find(tag) is not None for tag in ("skipped", "error", "failure")
            ),
            "测试缺失、重复、跳过或失败",
        )
        seen.add(node)
    missing = expected - seen
    require(not missing, "未执行的研发目标 " + ", ".join(sorted(missing)[:4]))
    return {"passed": len(seen), "mapped": len(expected), "xml_sha256": sha(xml)}


def suite_files(rows):
    files = bind(rows)
    if any(row["id"] == 1100 for row in rows):
        files.append("tests/production_workshop/test_cg_playback_followup.py")
    return files


def fingerprint(rows):
    files = {ROOT / name for name in suite_files(rows)}
    for module in ["frametrace", "tools"]:
        files.update((ROOT / module).glob("cg_*.py"))
    files.update(UI.glob("engineering.*"))
    files.update(UI.glob("surface.*"))
    files.update(
        ROOT / name
        for name in (
            "frametrace/cg_board.py",
            "frametrace/app.py",
            "frametrace/fusion.py",
            "frametrace/storage_profile.py",
        )
    )
    files.update((ROOT / "docs/cg").glob("*-next.md"))
    files.update((ROOT / "docs/cg").glob("*-stage.md"))
    return digest({str(f.relative_to(ROOT)): sha(f) for f in files})


def page(rows):
    data = json.dumps({"items": rows}, ensure_ascii=False, allow_nan=False).replace(
        "<", "\\u003c"
    )
    return (
        (UI / "engineering.html")
        .read_text()
        .replace(
            '<link rel="stylesheet" href="engineering.css">',
            "<style>" + (UI / "engineering.css").read_text() + "</style>",
        )
        .replace(
            '<script src="engineering.js"></script>',
            "<script>window.ftEngineering="
            + data
            + ";</script><script>"
            + (UI / "engineering.js").read_text()
            + "</script>",
        )
    )


def run(folder, *, stage=False):
    root = checked_volume()
    require(
        folder.resolve() == folder
        and (not root or root / "projects" in folder.parents),
        "需项目卷新目录",
    )
    rows = stage_catalog() if stage else next_catalog()
    before = fingerprint(rows)
    folder.mkdir(mode=0o700)
    results = []
    for i in range(0, 200, 50):
        batch = rows[i : i + 50]
        limit = batch[-1]["id"]
        xml = folder / f"{limit}.xml"
        with (folder / f"{limit}.log").open("xb") as stream:
            subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-m",
                    "pytest",
                    "-q",
                    "-rs",
                    "--tb=short",
                    "-p",
                    "no:cacheprovider",
                    f"--junitxml={xml}",
                    *suite_files(batch),
                ],
                cwd=ROOT,
                check=True,
                stdout=stream,
                stderr=subprocess.STDOUT,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k not in {"PYTEST_ADDOPTS", "PYTEST_PLUGINS"}
                },
            )
        results.append({"batch": limit, **read_suite(xml, batch)})
    require(
        before == fingerprint(rows), "测试期间实现、目录或索引有变化，请在新目录复跑"
    )
    evidence = {
        "source": before,
        "groups": results,
        "published": False,
        "signed_off": False,
    }
    (folder / "report.json").write_text(json.dumps(evidence, indent=2))
    (folder / "index.html").write_text(page([row | {"recorded": True} for row in rows]))
    return evidence


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("--stage", action="store_true", help="复核第 951 至 1150 项")
    args = p.parse_args()
    print(json.dumps(run(args.out, stage=args.stage)))
