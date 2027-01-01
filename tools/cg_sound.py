"""Build independent audio edits, apply physics-driven Foley, or verify a package."""

import argparse
import json
from pathlib import Path

from frametrace.cg_sound import verify_manifest
from frametrace.cg_sound_mix import add_contacts, assemble, verify
from tools.cg_sound_synth import script


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    mix = modes.add_parser("mix")
    for key in ("script", "takes", "plant", "output"):
        mix.add_argument(key, type=Path)
    mix.add_argument("--patch", action="append", nargs="+", default=[])
    mix.add_argument("--old-srt", type=Path)
    contact = modes.add_parser("contacts")
    for key in ("folder", "physics", "output"):
        contact.add_argument(key, type=Path)
    qa = modes.add_parser("verify")
    qa.add_argument("folder", type=Path)
    qa.add_argument("output", type=Path)
    qa.add_argument("--physics", type=Path)
    qa.add_argument("--reference", type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("需要全新的输出位置")
    if args.mode == "mix":
        replacements = {}
        for folder, *ids in args.patch:
            if not ids:
                parser.error("请明确要重录的句号")
            for i in ids:
                if not i.isdecimal() or int(i) in replacements:
                    parser.error("补录编号异常")
                replacements[int(i)] = Path(folder)
        lines = script(json.loads(args.script.read_text("utf-8")))
        assemble(
            args.output,
            lines,
            args.takes,
            replacements,
            args.plant,
            old_srt=args.old_srt,
        )
    elif args.mode == "contacts":
        add_contacts(args.folder, args.physics, args.output)
    else:
        if args.reference:
            verify_manifest(
                args.folder, json.loads(args.reference.read_text("utf-8"))["manifest"]
            )
        report = verify(args.folder, args.physics)
        with args.output.open("x", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    print(args.output)


if __name__ == "__main__":
    main()
