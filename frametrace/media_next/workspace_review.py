"""Read-only visual review of one ready, current workspace film revision."""

import re
import subprocess
import tempfile
from pathlib import Path

from .. import egress8
from ..advisor.datafilm import boolean, check, checksum, integer
from ..desk import current
from ..pipeline_registry.guard import read_json
from ..power_review.common import fields
from ..projects import Project
from . import local
from .pin_export import export_pins

MAX_BYTES = 512 * 1024**2
MAX_FRAMES = 4320


def _rights(db, pid, hashes):
    tables = {
        r[0] for r in db.execute("select name from sqlite_master where type='table'")
    }
    if "art_sources" in tables:
        edges = {}
        for asset, source in db.execute(
            "select asset,source from art_sources where pid=?", (pid,)
        ):
            edges.setdefault(asset, set()).add(source)
        pending = list(hashes)
        while pending:
            more = edges.get(pending.pop(), set()) - hashes
            hashes.update(more)
            pending.extend(more)
    if "rights_log" in tables:
        check(not egress8.inspect(db, hashes, []), "关联素材已撤回或过期")


def _snapshot(store, pid, v):
    with store.tx() as db:
        current(db, pid, v)
        row = db.execute(
            """select r.body,b.report from revision r join build b using(pid,v)
               where r.pid=? and r.v=? and b.status='ready' and b.error is null
               and not exists (select 1 from desk_archive where pid=r.pid and archived=1)""",
            (pid, v),
        ).fetchone()
        check(row and row["report"], "请使用未归档且已生成成片的当前修订")
        project = Project.model_validate_json(row["body"])
        check(project.kind == "film", "仅支持讲解工程")
        report = read_json(row["report"].encode("utf-8"), limit=2_000_000)
        check(
            type(report) is dict
            and {"sha256", "shots", "width", "height", "fps", "frames"}
            <= report.keys(),
            "生成回执缺少成片信息",
        )
        pin = checksum(report["sha256"])
        shots = report["shots"]
        check(
            type(shots) is list and len(shots) == len(project.shots),
            "分镜数量与回执不符",
        )
        cuts = []
        end = 0
        hashes = egress8.keys(project) | {pin}
        for shot, source in zip(shots, project.shots, strict=True):
            check(
                type(shot) is dict
                and {"id", "start_frame", "frames", "end_frame", "sha256"}
                <= shot.keys(),
                "生成回执缺少分镜信息",
            )
            check(
                shot["id"] == source.id and integer(shot["start_frame"]) == end,
                "分镜顺序或起点不符",
            )
            cuts.append(end)
            end += integer(shot["frames"], 1)
            check(integer(shot["end_frame"]) == end, "分镜终点不符")
            hashes.add(checksum(shot["sha256"]))
        _rights(db, pid, hashes)
        fps = integer(report["fps"], 1, 120)
        n = integer(report["frames"], 1)
        w, h = integer(report["width"], 1, 4096), integer(report["height"], 1, 2160)
        check(n == end, "分镜未覆盖整部成片")
        check(
            n <= min(180 * fps, MAX_FRAMES) and n * w * h <= MAX_FRAMES * 1280 * 720,
            "成片超出工作台逐帧预算，请分段或用本机命令行检查",
        )
        spec = {
            "width": w,
            "height": h,
            "fps": fps,
            "frames": n,
            "cuts": cuts,
            "codec": "h264",
        }
        return project, report, spec


def _file(root, name, limit):
    path = root / name
    check(
        not root.parent.is_symlink()
        and not root.is_symlink()
        and not path.is_symlink()
        and path.resolve(strict=True) == path
        and path.is_file()
        and 0 < path.stat().st_size <= limit,
        "生成文件不是本机普通文件或超出容量",
    )
    return path


def _verify(root, project, report):
    check(
        read_json(_file(root, "quality.json", 2_000_000).read_bytes()) == report,
        "生成报告与工作台回执不符",
    )
    check(
        Project.model_validate(
            read_json(_file(root, "project.json", 2_000_000).read_bytes())
        )
        == project,
        "分镜工程与当前修订不符",
    )
    return _file(root, "movie.mp4", MAX_BYTES)


def _review(store, pid, v, body):
    project, report, spec = _snapshot(store, pid, v)
    pin = report["sha256"]
    root = store.root / pid / str(v)
    src = _verify(root, project, report)
    plan = {**spec, **body}
    with tempfile.TemporaryDirectory(prefix="ft-review-") as tmp:
        folder = Path(tmp)
        # Pin exactly the bytes sent to FFmpeg; workspace replacements cannot
        # redirect decoding between validation and the second rights check.
        copy = folder / "movie.mp4"
        with src.open("rb") as inp, copy.open("xb") as out:
            while chunk := inp.read(1024**2):
                check(out.tell() + len(chunk) <= MAX_BYTES, "成片超过容量")
                out.write(chunk)
        check(local.sha(copy) == pin, "成片摘要与生成回执不符")
        try:
            meta, _ = local.streams(copy)
            check(
                meta["width"] == spec["width"]
                and meta["height"] == spec["height"]
                and int(meta["nb_frames"]) == spec["frames"]
                and 0 < float(meta["duration"]) <= 180,
                "成片画幅、帧数或时长与工作台预算不符",
            )
            video = local.visual(copy, meta, plan, folder)
            complete = boolean(video["coverage_complete"])
            decoded = integer(video["decoded"], 0, MAX_FRAMES)
            flagged = integer(video["flagged_frames"], 0, decoded)
            check(
                type(video["issues"]) is list
                and all(type(issue) is str for issue in video["issues"])
                and (not complete or decoded == spec["frames"])
                and (video["issues"] or (complete and not flagged)),
                "逐帧结果与检查范围不符",
            )
            files = export_pins(
                folder,
                {"source_sha256": pin, "video": video, "contract": {"video": plan}},
            )
            # At most one run opening per frame for each enabled detector.
            # MAX_FRAMES bounds the response. Never drop late-shot markers.
            pages = [read_json((folder / name).read_bytes()) for name in files]
        except KeyError as exc:
            raise ValueError("本机解码或逐帧结果缺少必要字段") from exc
    check(local.sha(_verify(root, project, report)) == pin, "检查期间成片发生变化")
    check(
        _snapshot(store, pid, v) == (project, report, spec), "检查期间生成回执发生变化"
    )
    return {
        "source_sha256": pin,
        "video": video,
        "issues": video["issues"],
        "state": "blocked" if video["issues"] else "review",
        "independent_acceptance": False,
        "pages": pages,
        "page_count": len(files),
    }


def review_master(store, pid, v, body):
    fields(body, "motion", "near_freeze")
    boolean(body["motion"])
    if "near_freeze" in body:
        check(body["motion"], "近似冻结需要开启运动检查")
        config = fields(body["near_freeze"], "min_frames tolerance")
        integer(config["min_frames"], 3, 240)
        integer(config["tolerance"], 1, 32)
    check(type(pid) is str and re.fullmatch(r"[0-9a-f]{32}", pid), "工程标识不符")
    integer(v, 1)
    try:
        return _review(store, pid, v, body)
    except (
        OSError,
        subprocess.SubprocessError,
        TypeError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RecursionError,
    ) as exc:
        raise ValueError("成片、生成回执或本机解码工具不可用") from exc
