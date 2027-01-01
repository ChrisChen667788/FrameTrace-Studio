"""Local CG snapshots, delta transfer and isolated restore. No publication."""

import argparse
import json
from datetime import date
from pathlib import Path

from frametrace import cg_delivery_next as inv
from frametrace import cg_delivery_next_io as io
from frametrace.cg_field import require
from frametrace.cg_render import checked_volume


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("freeze")
    q.add_argument("root", type=Path)
    q.add_argument("plan", type=Path)
    q.add_argument("dest", type=Path)
    for cmd in (
        "preflight",
        "pack",
        "diff",
        "estimate",
        "select",
        "trace",
        "check-source",
    ):
        q = sub.add_parser(cmd)
        if cmd in ("preflight", "pack", "check-source"):
            q.add_argument("root", type=Path)
        q.add_argument("snapshot", type=Path)
        if cmd in ("preflight", "pack", "diff", "estimate"):
            q.add_argument("--base", required=cmd == "diff", type=Path)
        if cmd in ("preflight", "pack"):
            q.add_argument("--day", default=date.today().isoformat())
            q.add_argument("--roles", nargs="*", default=[])
            q.add_argument("--revoked", nargs="*", default=[])
        if cmd == "pack":
            q.add_argument("dest", type=Path)
            q.add_argument("--audience", choices=["local", "review"], default="local")
        if cmd == "select":
            q.add_argument("span", nargs=2, type=int)
            q.add_argument("--role", default="shot")
            q.add_argument("--handle", type=int, default=0)
        if cmd == "trace":
            q.add_argument("ids", nargs="+")
            q.add_argument("--down", action="store_true")
        if cmd == "estimate":
            q.add_argument("--free", type=int, required=True)
            q.add_argument("--rate-bps", type=int, required=True)
            q.add_argument("--part-bytes", type=int, required=True)
    for cmd in ("verify", "restore", "apply", "rescue"):
        q = sub.add_parser(cmd)
        q.add_argument("folder", type=Path)
        q.add_argument("--pin", required=True)
        if cmd in ("apply", "rescue"):
            q.add_argument("other", type=Path)
            q.add_argument("--other-pin", required=True)
        if cmd != "verify":
            q.add_argument("dest", type=Path)
    a = p.parse_args(argv)
    root = checked_volume()
    if hasattr(a, "dest"):
        require(
            a.dest.resolve() == a.dest
            and (not root or root / "projects" in a.dest.parents),
            "只写入已核验项目卷新路径",
        )
    if getattr(a, "base", None):
        base = inv.validate(io.read(a.base))
    else:
        base = None
    if hasattr(a, "snapshot"):
        doc = inv.validate(io.read(a.snapshot))
    if a.cmd == "freeze":
        doc = inv.freeze(a.root, io.read(a.plan))
        io.write(a.dest, doc)
        result = io.summary(doc)
    elif a.cmd == "pack":
        result = io.pack(
            a.root,
            doc,
            a.dest,
            base,
            audience=a.audience,
            roles=a.roles,
            revoked=a.revoked,
            day=a.day,
        )
    elif a.cmd == "preflight":
        result = io.review(a.root, doc, a.day, a.roles, base, a.revoked)
    elif a.cmd == "diff":
        result = inv.changes(base, doc) | {"transfer": io.ledger(doc, base)}
    elif a.cmd == "estimate":
        result = {
            "space": io.space(doc, a.free, base),
            "network": io.transfer(doc, a.rate_bps, 2**22, 50, base),
            "volumes": io.volumes(doc, a.part_bytes, base),
        }
    elif a.cmd == "trace":
        result = inv.walk(doc["items"], a.ids, a.down)
    elif a.cmd == "select":
        result = inv.select(doc, a.span, [a.role], a.handle)
    elif a.cmd == "check-source":
        result = inv.inspect(a.root, doc)
    elif a.cmd == "verify":
        result = io.summary(io.verify(a.folder, a.pin))
    elif a.cmd == "restore":
        result = io.unpack(a.folder, a.pin, a.dest)
    elif a.cmd == "apply":
        result = io.apply(a.folder, a.pin, a.other, a.other_pin, a.dest)
    else:
        result = io.rescue(a.folder, a.pin, a.other, a.other_pin, a.dest)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return (
        2
        if (a.cmd == "preflight" and result["blockers"])
        or (a.cmd == "check-source" and result)
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
