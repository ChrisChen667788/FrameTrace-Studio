"""Offline, single-use review envelopes. Hosts and judges must be separate people."""

import argparse
import hashlib
import json
import secrets
import statistics
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .production import compact, expect, fingerprint, need, real
from .studio_ops.n099 import ALL
from .studio_ops.v500 import code


def load(p):
    return Path(p).read_bytes()


def hashfile(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write(p, obj):
    with Path(p).open("x") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def enroll(path, dest):
    data = json.loads(load(path))
    need(
        set(row["metric"] for row in data["metrics"]) == set(ALL)
        and len(data["metrics"]) == 28,
        "评测要求全部 28 项",
    )
    need(data["judges"] >= 2 and type(data["judges"]) == int, "至少两名评委")
    tests = {}
    for row in data["tasks"]:
        id = code(row["id"])
        need(
            id not in tests and type(row["cap"]) == int and row["cap"] > 0,
            "编号重复或预算无效",
        )
        tests[id] = dict(
            prompt=expect(row["prompt"], 5000),
            cap=row["cap"],
            materials=[
                hashfile(Path(path).parent / x) for x in row.get("materials", [])
            ],
        )
    need(tests, "没有题目")
    frozen = dict(tests=tests, metrics=data["metrics"], judges=data["judges"])
    write(dest, dict(plan=frozen, digest=fingerprint(frozen)))


def seal(frozen, records, folder):
    plan = json.loads(load(frozen))
    trials = json.loads(load(records))
    need(
        plan["digest"] == fingerprint(plan["plan"]) == trials["digest"], "清单发生变化"
    )
    need(
        set(trials["results"]) == set(plan["plan"]["tests"]),
        "参评题目缺漏或包含额外题目",
    )
    folder = Path(folder)
    folder.mkdir(mode=0o700)
    key = {}
    empty = {}
    with (
        tempfile.TemporaryDirectory() as tmp,
        zipfile.ZipFile(folder / "review.zip", "x") as z,
    ):
        for id, test in plan["plan"]["tests"].items():
            idx = secrets.token_hex(5)
            order = ["local", "volcano"]
            secrets.SystemRandom().shuffle(order)
            pair = trials["results"][id]
            need(set(pair) == set(order), "缺失参评方，未出片请登记失败")
            hashes = []
            for side, source in zip("AB", order):
                rec = pair[source]
                need(
                    rec["input"] == fingerprint(test) and rec["cap"] == test["cap"],
                    "输入或预算口径不一致",
                )
                need(
                    type(rec["ok"]) == bool
                    and type(rec["attempts"]) == int
                    and rec["attempts"] >= 1
                    and type(rec["paid"]) == int
                    and 0 <= rec["paid"],
                    "次数或费用不符",
                )
                real(rec["minutes"], 0)
                expect(rec["receipt"])
                if not rec["ok"]:
                    expect(rec["reason"])
                    hashes.append(None)
                    continue
                path = Path(records).parent / rec["file"]
                need(
                    path.resolve().is_relative_to(Path(records).parent.resolve())
                    and path.is_file()
                    and not path.is_symlink()
                    and path.suffix.lower() == ".mp4"
                    and hashfile(path) == rec["sha"],
                    "作品不符",
                )
                with path.open("rb") as f:
                    need(f.read(12)[4:8] == b"ftyp", "容器错误")
                out = Path(tmp) / f"{idx}-{side}.mp4"
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-xerror",
                        "-v",
                        "error",
                        "-protocol_whitelist",
                        "file",
                        "-f",
                        "mov",
                        "-i",
                        path,
                        "-map",
                        "0:v:0",
                        "-map",
                        "0:a:0?",
                        "-map_metadata",
                        "-1",
                        "-map_chapters",
                        "-1",
                        "-c:v",
                        "libx264",
                        "-crf",
                        "14",
                        "-threads",
                        "2",
                        "-c:a",
                        "aac",
                        "-b:a",
                        "192k",
                        out,
                    ],
                    timeout=900,
                    check=True,
                )
                probe = json.loads(
                    subprocess.check_output(
                        [
                            "ffprobe",
                            "-v",
                            "error",
                            "-show_entries",
                            "stream=nb_frames,codec_type",
                            "-of",
                            "json",
                            out,
                        ]
                    )
                )
                need(
                    any(
                        x["codec_type"] == "video" and int(x.get("nb_frames", 0))
                        for x in probe["streams"]
                    ),
                    "不可读成片",
                )
                hashes.append(hashfile(out))
                z.writestr(zipfile.ZipInfo(out.name), out.read_bytes())
            complete = all(hashes)
            if complete:
                need(len(set(hashes)) == 2, "两侧为同一份成片")
            key[idx] = dict(
                id=id,
                source=order,
                hashes=hashes,
                records=pair,
                eligible=bool(
                    complete and max(x["paid"] for x in pair.values()) <= test["cap"]
                ),
            )
            if complete:
                empty[idx] = dict(prompt=test["prompt"], A=None, B=None, reason="")
        z.writestr(
            "score.json", compact(dict(judge="", digest=plan["digest"], answers=empty))
        )
    audit = dict(plan=plan, private=key, package=hashfile(folder / "review.zip"))
    write(folder / "host.json", audit)
    (folder / "host.json").chmod(0o600)
    return fingerprint(audit)


def unblind(folder, commitment, sheets, *, require_panel=False):
    folder = Path(folder)
    audit = json.loads(load(folder / "host.json"))
    need(
        fingerprint(audit) == commitment
        and hashfile(folder / "review.zip") == audit["package"],
        "盲包被替换",
    )
    expected = {i for i, r in audit["private"].items() if all(r["hashes"])}
    judges = set()
    scored = {k: [] for k in expected}
    plan = audit["plan"]
    for p in sheets:
        s = json.loads(load(p))
        j = code(s["judge"]).casefold()
        panel = require_panel or "package" in s or "dimensions" in s
        if panel:
            need(
                s.get("package") == audit["package"]
                and s.get("dimensions")
                == ["技术准确性", "画面可读性", "讲解与节奏", "音画同步"],
                "盲包或评分维度不一致",
            )
        need(
            j not in judges
            and plan["digest"] == s["digest"]
            and set(s["answers"]) == expected,
            "评委重复、范围不符或漏评",
        )
        judges.add(j)
        for k, r in s["answers"].items():
            expect(r["reason"], 1200)
            rec = audit["private"][k]
            need(
                r["prompt"] == plan["plan"]["tests"][rec["id"]]["prompt"], "题目不一致"
            )
            a, b = real(r["A"], 0, 100), real(r["B"], 0, 100)
            if panel:
                seen, detail = r.get("coverage"), r.get("detail")
                need(
                    isinstance(seen, list)
                    and len(seen) == 2
                    and all(real(x, 0.9, 1) for x in seen),
                    "播放记录不足",
                )
                need(
                    isinstance(detail, list)
                    and len(detail) == 2
                    and all(
                        isinstance(row, list)
                        and len(row) == 4
                        and all(type(n) is int and 0 <= n <= 25 for n in row)
                        and sum(row) == score
                        for row, score in zip(detail, [a, b])
                    ),
                    "分项与总分不符",
                )
            scored[k].append(a - b if rec["source"][0] == "local" else b - a)
    need(len(judges) >= plan["plan"]["judges"], "缺少独立评审")
    return [
        dict(
            id=r["id"],
            valid=r["eligible"],
            delta=statistics.median(scored[k]) if r["eligible"] else None,
            records=r["records"],
        )
        for k, r in audit["private"].items()
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("op", choices=["freeze", "seal", "reveal", "reveal-panel"])
    parser.add_argument("items", nargs="+")
    args = parser.parse_args()
    if args.op == "freeze":
        enroll(*args.items)
    elif args.op == "seal":
        print(seal(*args.items))
    else:
        print(
            compact(
                unblind(
                    *args.items[:2],
                    args.items[2:],
                    require_panel=args.op == "reveal-panel",
                )
            )
        )


if __name__ == "__main__":
    main()
