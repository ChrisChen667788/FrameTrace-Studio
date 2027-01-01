"""Prepare local voice briefs, import owned clips, blind-listen, and patch a new stem."""

import argparse
import base64
import json
import os
import subprocess
from datetime import date
from pathlib import Path

from frametrace.advisor.cases_core import need
from frametrace.cg_cast import ROUTES, codes, intake, jury, minimax_audio, plan
from frametrace.cg_cast_audio import CLIP_LIMIT, rollback, splice
from frametrace.storage_profile import storage_root


def unique(pairs):
    need(len(dict(pairs)) == len(pairs), "重复 JSON 字段")
    return dict(pairs)


def read(p, limit=256000):
    need(
        p.is_file() and not p.is_symlink() and 0 < p.stat().st_size <= limit,
        "原件缺失、超限或为链接",
    )
    raw = p.read_bytes()
    need(len(raw) <= limit, "文件超限")
    return raw


def load(path, limit=256000):
    return json.loads(read(path, limit), object_pairs_hook=unique)


def dump(path, payload):
    data = (
        payload
        if isinstance(payload, bytes)
        else (
            json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        ).encode()
    )
    with path.open("xb") as f:
        f.write(data)


def request(task, dest):
    dest.mkdir(mode=0o700)
    dump(dest / "plan.json", task)
    dump(dest / "spoken.txt", task["subject"]["spoken"].encode())
    for route in ROUTES:
        req = task["routes"][route]
        template = {
            "request": req["request"],
            "actor": None,
            "producer": None,
            "job": None,
            "voice": task["brief"]["options"][route]["voice"],
            "fee_fen": None,
            "audio_sha256": None,
            "transcript": None,
            "recognizer": None,
            "grant": {
                "owner": None,
                "speaker": None,
                "site": task["brief"]["site"],
                "use": task["brief"]["use"],
                "start": None,
                "until": None,
                "revoked": None,
                "evidence_sha256": None,
            },
        }
        dump(dest / (route + ".json"), template)


def assess(folder, day):
    need(not folder.is_symlink(), "不接受外链工作区")
    task = load(folder / "plan.json")
    need(
        task == plan(task["brief"])
        and read(folder / "spoken.txt") == task["subject"]["spoken"].encode(),
        "讲稿或请求已变更，请重建",
    )
    takes = {}
    pending = {}
    for route in ROUTES:
        try:
            receipt = load(folder / (route + ".json"))
            grant = read(folder / (route + ".grant"), 8000000)
            clip = read(folder / (route + ".wav"), CLIP_LIMIT)
            takes[route] = intake(task, route, clip, grant, receipt, day)
        except (
            ValueError,
            OSError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
        ) as exc:
            pending[route] = (
                str(exc) if isinstance(exc, ValueError) else "请核对素材与音频工具"
            )
    return task, takes, pending


def prepare(folder, dest, day):
    task, takes, pending = assess(folder, day)
    dest.mkdir(mode=0o700)
    state = {
        "ready": sorted(takes),
        "pending": pending,
        "orders": 0,
        "winner": None,
        "signed_off": False,
    }
    if not pending:
        try:
            private, forms, files = jury(task, takes, codes())
        except ValueError as error:
            pending["trial"] = str(error)
    dump(dest / "preflight.json", state)
    if pending:
        return state
    dump(dest / "coordinator.json", private)
    public = dest / "listen"
    public.mkdir()
    for file, raw in files.items():
        dump(public / file, raw)
    for form in forms:
        dump(public / f"seat-{form['seat']}.json", form)
    from frametrace.cg_cast_listen import html

    dump(public / "index.html", html(task["subject"], forms))
    return state


def decide(folder, session, ballots, dest, day, stem=None):
    private = load(session / "coordinator.json")
    task, takes, pending = assess(folder, day)
    need(not pending, "原件缺失、素材改变或授权不再有效")
    votes = [load(p) for p in ballots]
    review, forms, files = jury(task, takes, private["assignment"], votes)
    from frametrace.cg_cast_listen import html

    need(
        read(session / "listen/index.html") == html(task["subject"], forms),
        "匿名页面已变化",
    )
    for form in forms:
        need(
            load(session / "listen" / f"seat-{form['seat']}.json") == form,
            "匿名选票模板已变化",
        )
    for k in ("revision", "source_sha256", "metrics", "fees_fen"):
        need(private[k] == review[k], "原件和首轮不匹配，撤销旧票")
    for file, raw in files.items():
        need(read(session / "listen" / file, 2000000) == raw, "匿名副本已变化")
    winner = review["winner"]
    rendered = None
    if winner and stem:
        master = read(stem, 116000000)
        clip = base64.b64decode(takes[winner]["wave"], validate=True)
        rendered = splice(
            master, task["brief"]["stem_sha256"], task["subject"]["window"], clip
        )
        need(rollback(*rendered) == master, "回退演练失败")
    dest.mkdir(mode=0o700)
    dump(dest / "decision.json", review)
    if rendered:
        changed, undo, receipt = rendered
        dump(dest / "preview.wav", changed)
        dump(dest / "undo.pcm", undo)
        dump(dest / "edit.json", receipt)
    return review


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for name in (
        "draft",
        "listen",
        "decide",
        "rollback",
        "minimax-wav",
        "archive",
        "review-cue",
    ):
        cmd = sub.add_parser(name)
        cmd.add_argument("source", type=Path)
        cmd.add_argument("out", type=Path)
        if name == "review-cue":
            cmd.add_argument("--cue", type=int, required=True)
        if name == "archive":
            cmd.add_argument("--moss", type=Path, required=True)
        if name == "decide":
            cmd.add_argument("--session", type=Path, required=True)
            cmd.add_argument("--votes", type=Path, nargs="+", required=True)
            cmd.add_argument("--stem", type=Path)
    a = p.parse_args()
    os.umask(0o077)
    base = storage_root()
    if base and base / "projects" not in a.out.resolve().parents:
        p.error("请使用工作盘项目目录")
    need(not a.out.exists() and not a.out.is_symlink(), "请使用新输出目录或文件")
    if a.action == "draft":
        request(plan(load(a.source)), a.out)
    if a.action == "minimax-wav":
        wav = minimax_audio(load(a.source, 25000000))
        from frametrace.cg_cast_audio import unpack

        unpack(wav)
        dump(a.out, wav)
    if a.action == "listen":
        print(json.dumps(prepare(a.source, a.out, date.today()), ensure_ascii=False))
    if a.action == "decide":
        result = decide(a.source, a.session, a.votes, a.out, date.today(), a.stem)
        print(result["state"], result["winner"] or "待复听")
    if a.action == "rollback":
        original = rollback(
            read(a.source / "preview.wav", 116000000),
            read(a.source / "undo.pcm", 4000000),
            load(a.source / "edit.json"),
        )
        dump(a.out, original)
    if a.action == "review-cue":
        from frametrace.cg_cast_archive import review_cue

        page, record = review_cue(a.source, a.cue)
        a.out.mkdir(mode=0o700)
        dump(a.out / "index.html", page)
        dump(a.out / "evidence.json", record)
    if a.action == "archive":
        from frametrace.cg_cast_archive import archive

        report, summary, trial = archive(a.source, a.moss)
        a.out.mkdir(mode=0o700)
        dump(a.out / "archive.json", report)
        dump(a.out / "summary.json", summary)
        dump(a.out / "next-line.json", trial)
        print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
