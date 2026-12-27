"""Split original shots on exact frame boundaries and verify the joined silent picture."""

import json
import subprocess
import tempfile
import urllib.parse
from pathlib import Path

from .. import media
from ..production import fingerprint, need
from ..studio_ops.v500 import code


def plan(project):
    need(
        project.kind == "film" and not project.voice and 2 <= len(project.shots) <= 24,
        "分镜分发支持 2–24 镜无声影片",
    )
    need(not any(s.asset for s in project.shots), "暂不分发外部素材")
    parts = []
    for shot in media._validate(project.model_dump()):
        _, pcm, _, _ = media._audio(shot, None, False)
        frames = len(pcm) // media.FRAME_BYTES
        parts.append((shot["id"], frames))
    need(sum(x[1] for x in parts) <= 2880, "合片上限 120 秒")
    return parts


def enqueue(db, key, who, project, batch):
    from . import collab as c

    c.guard_sources(db, project)
    batch = code(batch)
    need(len(batch) <= 44, "批次代号过长")
    source = fingerprint(project.model_dump())
    parts = plan(project)
    jobs = []
    for sid, frames in parts:
        job = code(f"{batch}.{sid}")
        need(
            not db.execute(
                "select 1 from team86_jobs where tenant=? and pid=? and v=? and job=?",
                (*key, job),
            ).fetchone(),
            "分镜工单号冲突",
        )
        db.execute(
            "insert into team86_jobs(tenant,pid,v,job,actor,actor_key,source,state,version,kind) values(?,?,?,?,?,?,?,'queued',1,'film')",
            (*key, job, who["name"], who["keyhash"], source),
        )
        db.execute(
            "insert into fleet86_segments values(?,?,?,?,?,?,?)",
            (*key, job, batch, sid, frames),
        )
        jobs.append(job)
    c.event(db, key, who, "split", batch=batch, source=source, jobs=jobs)
    return {"batch": batch, "jobs": jobs, "source": source}


def verify(path, frames):
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-f",
                "mov",
                "-count_frames",
                "-show_entries",
                "stream=codec_name,width,height,avg_frame_rate,nb_read_frames:frame=pts_time",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            check=True,
            timeout=60,
        )
        header = json.loads(result.stdout)
        (stream,) = header["streams"]
        need(
            stream["codec_name"] == "h264"
            and stream["width"] == 1280
            and stream["height"] == 720
            and int(stream["nb_read_frames"]) == frames
            and stream["avg_frame_rate"] == "24/1"
            and len(header["frames"]) == frames
            and all(
                abs(float(f["pts_time"]) - i / 24) < 0.0001
                for i, f in enumerate(header["frames"])
            ),
            "回片画幅、帧数或时间戳偏离分镜计划",
        )
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as exc:
        raise ValueError("分镜帧级验证失败") from exc


def index(client, batch):
    state = client.call("/state")
    rows = [s for s in state["segments"] if s["batch"] == batch]
    need(
        len(rows) >= 2
        and all(
            r["sid"] == f"S{i:02}"
            and r["job"] == batch + "." + r["sid"]
            and r["state"] in ("review", "signed")
            and r["sha"]
            and r["certificate"]
            for i, r in enumerate(rows, 1)
        )
        and len({r["source"] for r in rows}) == 1,
        "分镜尚未齐备、已失效或未获复核",
    )
    return rows


def join(client, batch, output: Path):
    from .collab import sha

    rows = index(client, code(batch))
    total = sum(r["frames"] for r in rows)
    need(total <= 2880 and output.suffix == ".mp4", "合片超限或输出扩展名无效")
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        directory = Path(tmp)
        listing = []
        for i, row in enumerate(rows):
            data = client.call(
                "/jobs/" + urllib.parse.quote(row["job"], safe="") + "/media"
            )
            need(sha(data) == row["sha"], "分镜回片摘要变化")
            piece = directory / f"clip{i}.mp4"
            piece.write_bytes(data)
            verify(piece, row["frames"])
            listing.append(f"file '{piece.name}'\nduration {row['frames'] / 24:.9f}\n")
        files = directory / "inputs.txt"
        files.write_text("".join(listing))
        movie = directory / "merged.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                str(files),
                "-map",
                "0:v:0",
                "-an",
                "-c:v",
                "copy",
                "-movflags",
                "+faststart",
                str(movie),
            ],
            check=True,
            timeout=120,
        )
        verify(movie, total)
        need(index(client, batch) == rows, "合片期间发生权限或版本变化")
        with output.open("xb") as dest:
            data = movie.read_bytes()
            dest.write(data)
    return {
        "batch": batch,
        "source": rows[0]["source"],
        "sha": sha(data),
        "frames": total,
        "shots": len(rows),
        "credentials": len({r["certificate"] for r in rows}),
        "physical_machines_verified": False,
        "release_approved": False,
    }
