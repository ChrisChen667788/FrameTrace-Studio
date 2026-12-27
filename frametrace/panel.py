"""Offline signed ballots bound to the anonymous review ZIP and the host's commitment."""

import argparse, statistics, tempfile
from types import SimpleNamespace
from pathlib import Path
from .paired86 import enroll, write, hashfile
from .receipts import subject, sha, registry, strict, validate, identifier
from .production import fingerprint, need, real, expect, seq
from .studio_ops.n097 import digest


def ballot(ctx, build, commitment, package, sheet):
    return subject(
        ctx,
        "ballot",
        dict(
            build=digest(build),
            commitment=digest(commitment),
            package=digest(package),
            sheet=sheet,
        ),
    )


def tally(ctx, build, raw):
    data = strict(raw)
    host = data["host"]
    plan = host["plan"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "frozen.json"
        enroll(Path(__file__).resolve().parents[1] / "docs/paired86.json", path)
        need(plan == strict(path.read_bytes()), "须使用发行包的冻结题本")
    tasks = plan["plan"]["tests"]
    cases = host["private"]
    need(
        len(cases) == len(tasks) and {r["id"] for r in cases.values()} == set(tasks),
        "配对任务缺失或重复",
    )
    totals = {}
    originals = set()
    anonymous = set()
    receipts = set()
    for k, r in cases.items():
        inputs = tasks[r["id"]]
        need(
            sorted(r["source"]) == ["local", "volcano"]
            and len(r["hashes"]) == 2
            and set(r["records"]) == set(r["source"]),
            "参评方不符",
        )
        valid = True
        for side, h in zip(r["source"], r["hashes"]):
            rec = r["records"][side]
            need(
                rec["input"] == fingerprint(inputs) and rec["cap"] == inputs["cap"],
                "题目或预算错配",
            )
            need(
                type(rec["attempts"]) is int
                and rec["attempts"] >= 1
                and type(rec["paid"]) is int
                and rec["paid"] >= 0
                and type(rec["ok"]) is bool,
                "缺费用、状态或重试记录",
            )
            real(rec["minutes"], 0)
            proof = digest(rec["receipt"])
            need(proof not in receipts, "需逐单原始凭据摘要")
            receipts.add(proof)
            if rec["ok"]:
                need(
                    digest(rec["sha"]) not in originals and digest(h), "重复或无效作品"
                )
                originals.add(rec["sha"])
                need(h not in anonymous, "匿名回片重复")
                anonymous.add(h)
            else:
                expect(rec["reason"])
                need(h is None, "失败任务不得冒充成片")
            valid = valid and rec["ok"] and rec["paid"] <= inputs["cap"]
        if all(r["hashes"]):
            need(len(set(r["hashes"])) == 2, "两侧成片一样")
            totals[k] = []
        need(valid is r["eligible"], "可比性标识不符")
    keys = registry(ctx)
    judges = set()
    for vote in seq(data["votes"], 50):
        sheet = vote["sheet"]
        req = ballot(ctx, build, fingerprint(host), host["package"], sheet)
        person = validate(keys, req, vote["signature"], "judge")
        need(person not in judges and person == sheet["judge"], "评委身份重复或不匹配")
        judges.add(person)
        need(
            sheet["digest"] == plan["digest"] and set(sheet["answers"]) == set(totals),
            "缺评或范围发生变化",
        )
        for k, a in sheet["answers"].items():
            r = cases[k]
            need(a["prompt"] == tasks[r["id"]]["prompt"], "评委题目不符")
            expect(a["reason"], 1200)
            diff = real(a["A"], 0, 100) - real(a["B"], 0, 100)
            totals[k].append(diff if r["source"][0] == "local" else -diff)
    need(len(judges) >= plan["plan"]["judges"], "需两位不同的授权评委")
    rows = []
    for k, r in cases.items():
        rows.append(
            dict(
                id=r["id"],
                valid=r["eligible"],
                median=statistics.median(totals[k]) if r["eligible"] else None,
                accounting={
                    p: {v: z[v] for v in ("paid", "attempts", "minutes", "ok")}
                    for p, z in r["records"].items()
                },
            )
        )
    return dict(
        type="ft-panel/1",
        build=build,
        records=sha(raw),
        judges=sorted(judges),
        cases=rows,
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["request", "tally"])
    parser.add_argument("project")
    parser.add_argument("revision", type=int)
    parser.add_argument("build")
    parser.add_argument("commitment")
    parser.add_argument("review", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("files", type=Path, nargs="+")
    a = parser.parse_args()
    ctx = SimpleNamespace(
        pid=identifier(a.project), v=a.revision, store=SimpleNamespace(root=Path.cwd())
    )
    package = hashfile(a.review)
    if a.action == "request":
        need(len(a.files) == 1, "每位评委提交一份评分表")
        return write(
            a.out,
            ballot(
                ctx, a.build, a.commitment, package, strict(a.files[0].read_bytes())
            ),
        )
    host = strict(a.files[0].read_bytes())
    need(
        fingerprint(host) == a.commitment and host["package"] == package,
        "密封前后清单或盲包变化",
    )
    need(
        len(a.files) >= 5 and len(a.files) % 2 == 1, "需主持清单和成对的评分及签名文件"
    )
    votes = [
        dict(sheet=strict(p.read_bytes()), signature=strict(s.read_bytes()))
        for p, s in zip(a.files[1::2], a.files[2::2])
    ]
    a.out.mkdir(mode=0o700)
    path = a.out / "records.json"
    write(path, dict(host=host, votes=votes))
    write(a.out / "panel.json", tally(ctx, a.build, path.read_bytes()))


if __name__ == "__main__":
    main()
