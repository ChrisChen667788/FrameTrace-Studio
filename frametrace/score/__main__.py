"""Read-only check of local preview files against a retained mix receipt."""

import argparse
import hashlib
import json
from pathlib import Path

from ..advisor.datafilm import check
from ..pipeline_registry.guard import unique
from .mix import _pcm
from .proof import validate


def verify(receipt, music, mixed, dialogue=None):
    seconds = validate(receipt)
    for name, label, data in (("music", "配乐", music), ("mix", "混音", mixed)):
        check(
            hashlib.sha256(data).hexdigest() == receipt[name + "_sha256"],
            label + "文件与回执不符",
        )
        pcm, _ = _pcm(data, seconds, 2)
        check(
            hashlib.sha256(pcm).hexdigest() == receipt[name + "_pcm_sha256"],
            label + "样点与回执不符",
        )
    if dialogue is not None:
        check(
            hashlib.sha256(dialogue).hexdigest() == receipt["dialogue_sha256"],
            "旁白与回执不符",
        )
        _pcm(dialogue, seconds, 1)
    return {
        "matched": True,
        "dialogue_checked": dialogue is not None,
        "mix_pcm_sha256": receipt["mix_pcm_sha256"],
        "independent_acceptance": False,
    }


def read(path, limit):
    check(path.is_file() and path.stat().st_size <= limit, "文件不可读或过大")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    check(len(data) <= limit, "文件过大")
    return data


def main():
    cli = argparse.ArgumentParser(
        description="按留存回执离线比对本机试听文件。只检查一致性，不评定许可或来源真实性。"
    )
    cli.add_argument("receipt", type=Path, help="混音回执 JSON")
    cli.add_argument("music", type=Path, help="源轨 WAV")
    cli.add_argument("mixed", type=Path, help="混音 WAV")
    cli.add_argument("--dialogue", type=Path, help="可选，原始单声道对白 WAV")
    args = cli.parse_args()
    try:
        proof = json.loads(read(args.receipt, 4096), object_pairs_hook=unique)
        report = verify(
            proof,
            read(args.music, 54_000_000),
            read(args.mixed, 54_000_000),
            read(args.dialogue, 18_000_000) if args.dialogue else None,
        )
    except (OSError, RecursionError, ValueError, TypeError, KeyError) as exc:
        cli.error(str(exc))
    print(json.dumps(report))


if __name__ == "__main__":
    main()
