"""Select exact acceptance tests from the cumulative alpha build."""

import argparse, json, re, subprocess, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = json.loads((root / "docs" / "release-plan.json").read_text(encoding="utf-8"))
rows = {r["n"]: r for r in spec["releases"]}
assert sorted(rows) == list(range(2, 52))
extras = {
    9: ["test_desk.py::test_conflicting_missing_lexicon"],
    44: ["test_handoff.py::test_rights_change_invalidates_review"],
    50: ["test_vault_safety.py"],
}
parser = argparse.ArgumentParser(
    description="Run a selected acceptance range on the cumulative source."
)
parser.add_argument(
    "start", type=int, choices=range(2, 52), metavar="START", nargs="?", default=2
)
parser.add_argument("end", type=int, choices=range(2, 52), metavar="END", nargs="?")
parser.add_argument("--list", action="store_true")
parser.add_argument("--all", action="store_true")
parser.add_argument("--junit", type=Path)
args = parser.parse_args()
lo, hi = (2, 51) if args.all else (args.start, args.end or args.start)
if hi < lo:
    parser.error("结束编号不得早于开始编号")
tests = []
for n in range(lo, hi + 1):
    row = rows[n]
    ref = row["suite"] + "::" + row["test"]
    if not re.fullmatch(r"test_[a-z0-9_]+\.py::test_[a-z0-9_]+", ref):
        parser.error("验收项格式错误")
    print(f"α{n}  {row['title']}  {ref}", flush=True)
    tests.extend(["tests/" + p for p in [ref, *extras.get(n, [])]])
if not args.list:
    if args.junit:
        tests.append("--junitxml=" + str(args.junit.resolve()))
    sys.exit(subprocess.call([sys.executable, "-m", "pytest", "-q", *tests], cwd=root))
