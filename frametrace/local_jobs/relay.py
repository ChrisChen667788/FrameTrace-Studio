"""Trusted offline relay. Transport is operator managed, never via a shared SQLite file."""

import argparse
import base64
import io
import json
import os
import platform
import time
from pathlib import Path

from PIL import Image

from ..pipeline_registry.guard import need
from ..runtime_next.common import number
from . import media
from .storage import atomic, sha


def _save(path, record):
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as f:
        json.dump(record, f)
        f.flush()
        os.fsync(f.fileno())


def dispatch(q, batch, target, node, *, approved=False, ttl=600):
    need(approved is True and not target.exists(), "需授权并指定新文件")
    job = q._job(batch)
    q._check(job, "send")
    lease = q.claim(node, ttl, frame_batch=batch)
    need(lease is not None, "没有可派发的图像帧")
    try:
        spec = lease["spec"]
        image = media._image(q.read("cache", spec["source"]).read_bytes())
        # Strip metadata. No paths, project data, PDF, or audio leave this host.
        plate = io.BytesIO()
        image.info.clear()
        image.save(plate, "PNG")
        ticket = {
            "token": lease["token"],
            "index": lease["idx"],
            "until": min(lease["until"], *(json.loads(job["clocks"]).values())),
            "width": spec["width"],
            "height": spec["height"],
            "count": spec["count"],
            "plate": base64.b64encode(plate.getvalue()).decode("ascii"),
        }
        with atomic(q.db):
            need(q._valid(lease), "租约失效")
            q._check(q._job(batch), "send")
            _save(target, ticket)
            q._event(
                batch, "exported", "frame", lease["idx"], node, until=ticket["until"]
            )
        return {"index": lease["idx"], "until": ticket["until"]}
    except Exception:
        with atomic(q.db):
            q.db.execute(
                "UPDATE parts SET token=NULL,state='pending',until=NULL WHERE token=?",
                (lease["token"],),
            )
        raise


def render(ticket, receipt):
    packet = json.loads(media.load(ticket, 96 << 20))
    spec = {
        "count": number(packet["count"], 2, 3600),
        "width": number(packet["width"], 16, 3840),
        "height": number(packet["height"], 16, 2160),
    }
    index = number(packet["index"], 0, spec["count"] - 1)
    need(
        time.time() < packet["until"]
        and isinstance(packet["token"], str)
        and len(packet["token"]) == 32,
        "无效或过期的帧申请",
    )
    start = time.perf_counter()
    image = media._image(base64.b64decode(packet["plate"], validate=True))
    data = media.motion(image, spec, index)
    seconds = time.perf_counter() - start
    need(time.time() < packet["until"], "帧申请过期")
    _save(
        receipt,
        {
            "token": packet["token"],
            "index": index,
            "seconds": seconds,
            "digest": sha(data),
            "image": base64.b64encode(data).decode("ascii"),
        },
    )
    return {
        "index": index,
        "seconds": seconds,
        "architecture": platform.machine(),
        "executor": "cpu",
    }


def collect(q, receipt):
    packet = json.loads(media.load(receipt, 64 << 20))
    row = q.db.execute(
        "SELECT * FROM parts WHERE token=? AND state='running' AND step='frame'",
        (packet["token"],),
    ).fetchone()
    need(
        row and row["idx"] == packet["index"] and q._valid(row),
        "已撤回、重复、过期或错帧",
    )
    job = q._job(row["batch"])
    fetch_binding = q._check(job, "fetch")
    spec = json.loads(job["spec"])
    lease = dict(row) | {"spec": spec, "binding": q._check(job, "reuse")}
    data = base64.b64decode(packet["image"], validate=True)
    need(sha(data) == packet["digest"], "回片摘要变化")
    started = time.perf_counter()
    expected = media.motion(
        media._image(q.read("cache", spec["source"]).read_bytes()), spec, row["idx"]
    )
    need(data == expected, "与原图及运动曲线不符")
    check_seconds = time.perf_counter() - started
    need(
        q.finish(
            lease,
            data,
            check_seconds,
            {"verified_return": True},
            fetch_binding=fetch_binding,
        ),
        "接收时已失效",
    )
    return {"batch": row["batch"], "index": row["idx"], "verified": True}


def main():
    parser = argparse.ArgumentParser(description="镜证离线帧节点")
    parser.add_argument("ticket", type=Path)
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(render(args.ticket, args.receipt)))
    except (ValueError, OSError, TypeError, LookupError, Image.DecompressionBombError):
        parser.error("申请无效、已过期或无法写入回片")


if __name__ == "__main__":
    main()
