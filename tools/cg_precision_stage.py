"""Read-only STEP and assembly diagnostics. No rendering or commercial approval."""

import argparse
import json
from pathlib import Path

from frametrace import cg_precision_stage as g
from frametrace import cg_precision_stage_io as review
from frametrace.cg_assembly_next_reopen import _load
from frametrace.cg_field import require
from frametrace.cg_render import checked_volume


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    cmds = ap.add_subparsers(dest="action", required=True)
    for verb in ("inspect", "gauge", "compare", "assembly", "replay"):
        q = cmds.add_parser(verb)
        q.add_argument("source", type=Path)
        if verb == "compare":
            q.add_argument("revised", type=Path)
        if verb in ("gauge", "replay"):
            q.add_argument("bundle", type=Path)
        if verb == "gauge":
            q.add_argument("--radius", required=True, type=float)
            q.add_argument("--shift", required=True, type=float)
            q.add_argument("--duration", default=1.0, type=float)
            q.add_argument("--face", type=int)
            q.add_argument("--sha256")
        if verb == "replay":
            q.add_argument("--pin", required=True)
    a = ap.parse_args(argv)
    if a.action == "gauge":
        root = checked_volume()
        require(
            not root or root / "projects" in a.bundle.parents, "必须在核验项目盘下输出"
        )
        out = review.publish(
            a.source,
            {
                "radius": a.radius,
                "shift": a.shift,
                "duration": a.duration,
                "face": a.face,
            },
            a.bundle,
            a.sha256,
        )
    elif a.action == "replay":
        out = review.replay(a.source, a.bundle, a.pin)
    elif a.action == "assembly":
        out = review.job_body(a.source.parent, _load(a.source))
    else:
        shape, pin = g.read_step(a.source)
        out = dict(source_sha256=pin, signed_off=False, **g.describe(shape))
        if a.action == "inspect":
            out.update(holes=g.bores(shape))
        if a.action == "compare":
            revised, other = g.read_step(a.revised)
            out.update(revised_sha256=other, changes=g.compare(shape, revised))
    print(json.dumps(out, ensure_ascii=False, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
