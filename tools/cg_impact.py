"""Independent first-contact demonstration, always written to a new file."""

import argparse
from pathlib import Path

from frametrace.cg_field import require
from frametrace.cg_impact import replay
from frametrace.cg_render import checked_volume
from tools.cg_refine import read, write


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("report", type=Path)
    a = p.parse_args()
    root = checked_volume()
    require(
        a.report == a.report.resolve()
        and (not root or root / "projects" in a.report.parents),
        "Use independent project",
    )
    result = replay(read(a.source))
    write(a.report, result)
    require(result == read(a.report), "Report changed")
    print(result["counts"], {k: v["max_abs"] for k, v in result["modes"].items()})


if __name__ == "__main__":
    main()
