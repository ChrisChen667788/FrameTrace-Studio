"""Local CPU shard exchange. This tool never executes or modifies a Cycles job."""

import argparse
import json
from pathlib import Path

from frametrace import cg_leases as leases
from frametrace.storage_profile import storage_root
from tools.cg_refine import read


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in (
        "init",
        "timeline",
        "bind-legacy",
        "claim",
        "heartbeat",
        "release",
        "receive",
        "status",
        "verify",
    ):
        p = sub.add_parser(name)
        p.add_argument("folder", type=Path)
        if name == "timeline":
            p.add_argument("--manifest", type=Path, required=True)
            p.add_argument("--step", type=int, required=True)
        if name in ("init", "bind-legacy"):
            p.add_argument("--plan", type=Path, required=True)
        if name in ("claim", "heartbeat", "release", "receive"):
            p.add_argument("--worker", required=True)
        if name in ("claim", "heartbeat"):
            p.add_argument("--ttl", type=int, default=300)
        if name in ("heartbeat", "release", "receive"):
            p.add_argument("--token", required=True)
        if name == "receive":
            p.add_argument("--sha256", required=True)
    args = parser.parse_args(argv)
    root = storage_root()
    folder = args.folder.absolute()
    if folder.resolve() != folder or (
        root and (root / "projects") not in folder.parents
    ):
        parser.error("使用独立项目目录，禁止重定向或修改现役队列")
    if args.action == "init":
        result = leases.initialize(folder, read(args.plan))
    elif args.action == "bind-legacy":
        result = leases.bind_legacy(folder, read(args.plan))
    elif args.action == "timeline":
        result = leases.initialize(
            folder, leases.timeline_plan(read(args.manifest), args.step)
        )
    elif args.action == "claim":
        result = leases.claim(folder, args.worker, args.ttl)
    elif args.action == "heartbeat":
        result = leases.renew(folder, args.worker, args.token, args.ttl)
    elif args.action == "release":
        result = leases.release(folder, args.worker, args.token)
    elif args.action == "receive":
        result = leases.receive(folder, args.worker, args.token, args.sha256)
    else:
        result = leases.status(folder, verify=args.action == "verify")
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
