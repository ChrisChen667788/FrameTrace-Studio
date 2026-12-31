"""Split original shots on exact frame boundaries and verify the joined silent picture."""

import json
import os
import shutil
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


def frame_table(path, count):
    """Decode each segment and the final stream in display order, ignoring shifted timestamps."""
    try:
        raw = subprocess.check_output(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-protocol_whitelist",
                "file",
                "-f",
                "mov",
                "-i",
                str(path),
                "-map",
                "0:v:0",
                "-an",
                "-fps_mode",
                "passthrough",
                "-pix_fmt",
                "yuv420p",
                "-f",
                "framehash",
                "-hash",
                "sha256",
                "-",
            ],
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError("解码分镜失败，原文件未替换") from exc
    values = [
        r.rsplit(b",", 1)[-1].strip()
        for r in raw.splitlines()
        if r and not r.startswith(b"#")
    ]
    need(len(values) == count and all(len(v) == 64 for v in values), "分镜帧指纹不完整")
    return values


def index(client, batch):
    state = client.call("/state")
    rows = [s for s in state["segments"] if s["batch"] == batch]
    need(
        2 <= len(rows) == state.get("shot_count") <= 24
        and all(
            r["sid"] == f"S{i:02}"
            and r["job"] == batch + "." + r["sid"]
            and r["state"] in ("review", "signed")
            and r["sha"]
            and r["certificate"]
            and r["source"] == state.get("project_sha")
            and type(r["frames"]) is int
            and r["frames"] > 0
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
    if os.path.lexists(output):
        raise FileExistsError(output)
    expected = []
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        directory = Path(tmp)
        listing = []
        for i, row in enumerate(rows):
            data = client.call(
                "/jobs/" + urllib.parse.quote(row["job"], safe="") + "/media"
            )
            need(sha(data) == row["sha"], "分镜回片摘要变化")
            need(
                shutil.disk_usage(directory).free
                >= 2 * len(data)
                + sum(p.stat().st_size for p in directory.glob("*.mp4"))
                + 1048576,
                "临时空间不足，保留原分镜与旧母片",
            )
            piece = directory / f"clip{i}.mp4"
            piece.write_bytes(data)
            verify(piece, row["frames"])
            expected.extend(frame_table(piece, row["frames"]))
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
        need(frame_table(movie, total) == expected, "合片与原分镜逐帧不符，禁止交付")
        data = movie.read_bytes()
        with movie.open("rb") as src:
            os.fsync(src.fileno())
        need(index(client, batch) == rows, "合片期间发生权限或版本变化")
        # Same-directory link is atomic and cannot replace a competing writer.
        os.link(movie, output)
    return {
        "batch": batch,
        "source": rows[0]["source"],
        "sha": sha(data),
        "frames": total,
        "decoded_frames_sha256": sha(b"\n".join(expected)),
        "shots": len(rows),
        "credentials": len({r["certificate"] for r in rows}),
        "physical_machines_verified": False,
        "release_approved": False,
    }
