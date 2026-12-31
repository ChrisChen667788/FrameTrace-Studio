"""Recover an existing same-project, internal narration track without synthesis."""

from __future__ import annotations

import argparse
import io
import json
import re
import sqlite3
import struct
import wave
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from ..decision_local.files import digest, emit, output
from ..handoff import Dossier
from ..handoff_io import UPPER, checked_json, inspect_zip, sha
from ..pipeline_registry.guard import encoded, need
from ..projects import Project
from ..studio_ops.v102 import permission

FPS, RATE = 24, 48000
SAMPLES = RATE // FPS
FORMAT = "frametrace-internal-narration/1"


def _read(path, limit):
    need(path.is_file() and not path.is_symlink(), "缺少原件或文件是链接")
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    need(0 < len(data) <= limit, "文件为空或超限")
    return data


def _wav(pcm):
    data = io.BytesIO()
    with wave.open(data, "wb") as out:
        out.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
        out.writeframes(pcm)
    return data.getvalue()


def _split(master, frames, cuts):
    need(type(frames) is int and 0 < frames <= 24 * 1440, "帧数超限")
    need(isinstance(cuts, list) and 1 <= len(cuts) <= 24, "镜头清单缺失")
    # Only the stock renderer's canonical 44-byte PCM header is portable.
    size = 2 * frames * SAMPLES
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        size + 36,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        RATE,
        2 * RATE,
        2,
        16,
        b"data",
        size,
    )
    need(
        len(master) == 44 + size and master[:44] == header,
        "母带必须为与画面等长的 48 kHz 单声道 16 位 PCM",
    )
    pos, files, rows = 0, {}, []
    for cut in cuts:
        need(isinstance(cut, dict), "镜头信息错误")
        sid, n = cut.get("id"), cut.get("frames")
        need(sid == f"S{len(rows) + 1:02}", "镜号必须从 S01 连续排列")
        need(
            type(n) is int
            and n > 0
            and pos + n <= frames
            and type(cut.get("start_frame")) is int
            and cut["start_frame"] == pos
            and type(cut.get("end_frame")) is int
            and cut["end_frame"] == pos + n,
            "镜头边界有重叠、空洞或越界",
        )
        start = pos * SAMPLES
        pos += n
        end = pos * SAMPLES
        files[sid] = memoryview(master)[44 + 2 * start : 44 + 2 * end]
        rows.append(
            {
                "id": sid,
                "frames": n,
                "start_frame": pos - n,
                "end_frame": pos,
                "start_sample": start,
                "end_sample": end,
                "sha256": sha(_wav(files[sid])),
            }
        )
    need(pos == frames, "镜头未完整覆盖原声")
    return rows, files


def _source(bundle, dossier):
    project, _, names = inspect_zip(bundle)
    need(
        project == dossier.p and project.kind == "film" and project.voice,
        "工程包与指定影片修订不一致",
    )
    need(
        {"narration.wav", "movie.mp4", "quality.json"} <= set(names),
        "缺少原声或画面凭据",
    )
    with zipfile.ZipFile(io.BytesIO(bundle)) as z:
        need(z.getinfo("quality.json").file_size <= 4 * 1024**2, "报告过大")
        report = checked_json(z.read("quality.json"))
        master = z.read("narration.wav")
        need(sha(z.read("movie.mp4")) == dossier.artifact, "成片已替换")
    return _matched(project, report, master, dossier)


def _direct(folder, dossier):
    project = Project.model_validate(
        checked_json(_read(folder / "project.json", 1024**2))
    )
    need(
        project == dossier.p and project.kind == "film" and project.voice,
        "本机修订不一致",
    )
    report = checked_json(_read(folder / "quality.json", 4 * 1024**2))
    master = _read(folder / "narration.wav", 44 + 24 * 1440 * SAMPLES * 2)
    return _matched(project, report, master, dossier)


def _matched(project, report, master, dossier):
    need(
        isinstance(report, dict)
        and report == dossier.report
        and report.get("audio") is True
        and report.get("fps") == FPS,
        "复建报告与本机原修订不一致",
    )
    shots = report.get("shots")
    rows, files = _split(master, report.get("frames"), shots)
    need([r["id"] for r in rows] == [s.id for s in project.shots], "镜头顺序不符")
    need(
        report.get("master")
        == {
            "rate": RATE,
            "channels": 1,
            "samples": report["frames"] * SAMPLES,
            "sha256": sha(master),
        },
        "原声已替换",
    )
    return master, rows, files


def _check(path, expected, pid=None, revision=None):
    data = _read(path / "timeline.json", 65536)
    need(sha(data) == expected, "与发件人单独提供的时间线指纹不符")
    info = checked_json(data)
    need(
        isinstance(info, dict)
        and set(info)
        == {
            "format",
            "project",
            "revision",
            "review",
            "master",
            "frames",
            "rate",
            "fps",
            "movie",
            "package",
            "until",
            "external",
            "shots",
        }
        and info.get("format") == FORMAT
        and type(info["project"]) is str
        and re.fullmatch("[0-9a-f]{32}", info["project"])
        and all(
            type(info[k]) is str and re.fullmatch("[0-9a-f]{64}", info[k])
            for k in ("movie", "package", "master")
        )
        and all(
            type(info[k]) is int and 0 < info[k] < 2**63
            for k in ("review", "revision", "fps", "rate")
        )
        and info.get("fps") == FPS
        and info.get("rate") == RATE
        and info.get("external") is False,
        "不支持此轨道说明",
    )
    need(pid is None or pid == info["project"], "项目不一致")
    need(
        revision is None or type(revision) is int and revision == info["revision"],
        "修订不一致",
    )
    need(
        isinstance(info.get("until"), str)
        and date.fromisoformat(info["until"]) >= date.today(),
        "离线许可已过期",
    )
    master = _read(path / "narration.wav", 160 * 1024**2)
    need(sha(master) == info.get("master"), "原声母带摘要不符")
    rows, files = _split(master, info.get("frames"), info.get("shots"))
    need(encoded(info["shots"]) == encoded(rows), "样点或分镜摘要不一致")
    allowed = {"timeline.json", "narration.wav"}
    for sid, pcm in files.items():
        audio = _wav(pcm)
        name = sid + ".wav"
        allowed.add(name)
        need(_read(path / name, len(audio)) == audio, "分镜音频与原声不一致")
    need({p.name for p in path.iterdir()} == allowed, "轨道目录包含未申明的文件")
    return {
        "timeline_sha256": expected,
        "master": info["master"],
        "shots": len(rows),
        "samples": info["frames"] * SAMPLES,
        "until": info["until"],
        "external": False,
        "customer_approved": False,
        "live_rights_checked": False,
    }


def verify(source, expected, pid=None, revision=None):
    source = Path(source)
    need(not source.is_symlink() and source.is_dir(), "请提供原始轨道目录")
    return _check(source, expected, pid, revision)


def export(workspace, pid, revision, review_id, destination, direct=False):
    root = Path(workspace)
    dbfile = root / "workspace.sqlite"
    need(
        isinstance(pid, str)
        and re.fullmatch("[0-9a-f]{32}", pid)
        and type(revision) is int
        and 0 < revision < 2**63
        and type(review_id) is int
        and review_id > 0,
        "请指定工程、修订和本机复核记录",
    )
    folder = root / pid / str(revision)
    need(
        not any(p.is_symlink() for p in (root, dbfile, root / pid, folder))
        and dbfile.is_file(),
        "不能通过链接或缺失的工作区接管",
    )
    dest = Path(destination)
    need(
        not dest.resolve().is_relative_to(root.resolve())
        and not any((p / "workspace.sqlite").exists() for p in dest.resolve().parents),
        "请另选工作区外的空白路径",
    )
    packet = folder / "bundle.zip"

    def packet_hash():
        need(
            packet.is_file() and not packet.is_symlink() and packet.stat().st_size > 0,
            "原工程包不可用",
        )
        return digest(packet)

    # Don't initialise Store: opening a second Store can cancel active builds.
    # Roll back even the CREATE IF NOT EXISTS statements in Dossier and rights.
    with closing(
        sqlite3.connect(dbfile.resolve().as_uri() + "?mode=rw", uri=True, timeout=3)
    ) as db:
        db.row_factory = sqlite3.Row

        def snapshot():
            db.execute("BEGIN IMMEDIATE")
            live = Dossier(SimpleNamespace(root=root), db, pid, revision)
            need(
                not live.block and live.review and live.review["id"] == review_id,
                "本机复核缺失、过期、已撤回或仍有阻断项",
            )
            return live

        d = snapshot()
        db.rollback()
        # ZIP inspection, ffprobe and splitting must not hold a writer lock.
        if direct:
            package = packet_hash()
            master, rows, files = _direct(folder, d)
        else:
            bundle = _read(packet, UPPER)
            master, rows, files = _source(bundle, d)
            package = sha(bundle)
            del bundle
        h = sha(master)

        def authority():
            live = snapshot()
            need(
                live.p == d.p and live.report == d.report and live.review == d.review,
                "原工程或复核已变化，请重新接管",
            )
            sources = live.authorize(
                "原声接管", "internal", [package, h, *(r["sha256"] for r in rows)]
            )
            need(
                permission(db, h) in {"仅内部", "允许展示"},
                "母带尚无有效的内部许可登记",
            )
            dates = [date.fromisoformat(live.review["until"])]
            ledger = {}
            for source in sources:
                right = db.execute(
                    "select * from rights_log where sha=? order by id desc limit 1",
                    (source,),
                ).fetchone()
                if not right:
                    continue
                if source == h:
                    need(
                        right["pid"] == pid and bool((right["proof"] or "").strip()),
                        "请核对本项目的母带授权依据",
                    )
                need(
                    right["scope"] in {"仅内部", "允许展示"}, "原声依赖的授权状态不可用"
                )
                dates.append(date.fromisoformat(right["until"]))
                ledger[source] = tuple(right)
            return min(dates), ledger

        until, rights = authority()
        db.rollback()
        with output(dest) as stage:
            (stage / "narration.wav").write_bytes(master)
            for sid in files:
                (stage / (sid + ".wav")).write_bytes(_wav(files[sid]))
            files.clear()
            del master
            emit(
                stage / "timeline.json",
                {
                    "format": FORMAT,
                    "project": pid,
                    "revision": revision,
                    "review": review_id,
                    "master": h,
                    "frames": d.report["frames"],
                    "rate": RATE,
                    "fps": FPS,
                    "movie": d.artifact,
                    "package": package,
                    "until": until.isoformat(),
                    "external": False,
                    "shots": rows,
                },
            )
            result = _check(stage, sha((stage / "timeline.json").read_bytes()))
            need(packet_hash() == package, "原工程包已变动")
            if direct:
                d.verify("narration.wav", h)
            # Keep the final transaction until the staged directory is published.
            need(authority() == (until, rights), "暂存期间授权发生变化，请重新核验")
        return dict(result, live_rights_checked=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="op", required=True)
    exp = commands.add_parser("export")
    exp.add_argument("--workspace", required=True)
    exp.add_argument("--pid", required=True)
    exp.add_argument("--revision", required=True, type=int)
    exp.add_argument("--review-id", required=True, type=int)
    exp.add_argument("--destination", required=True)
    exp.add_argument(
        "--direct", action="store_true", help="使用本机已生成的原件，不展开 ZIP"
    )
    check = commands.add_parser("verify")
    check.add_argument("--source", required=True)
    check.add_argument("--expected", required=True)
    check.add_argument("--pid")
    check.add_argument("--revision", type=int)
    params = vars(parser.parse_args())
    fn = export if params.pop("op") == "export" else verify
    try:
        print(json.dumps(fn(**params), ensure_ascii=False))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error):
        if fn is verify:
            parser.error("轨道校验失败，请核对原始摘要、项目修订、许可日期及音频内容")
        parser.error("导出失败，请核对当前复核、母带许可、工程原件及全新输出目录")


if __name__ == "__main__":
    main()
