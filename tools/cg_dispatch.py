"""Offline single-frame Cycles handoff. The coordinator owns SQLite; workers never mount it."""

import json
import math
import re
import shutil
import tempfile
import time
from pathlib import Path

from frametrace import cg_leases as leases
from frametrace.cg_field import require
from frametrace.cg_proof import plan_for
from frametrace.cg_render import (
    RESERVE,
    digest,
    exclusive,
    guard,
    read,
    run_child,
    write,
)
from frametrace.fusion import LENGTH, NAMES, moment, sha, shutter_for
from tools import cg_archive, cg_grade

DRIVER = Path(cg_archive.__file__).with_name("blender_cg_archive.py").resolve()
FUSION = DRIVER.parents[1] / "frametrace/fusion.py"
SOURCES = {
    "blend": "work/湿磨装配-材质细化.blend",
    "physics": "physics/input.json",
    "map": "work/preview/frames.json",
}
ATTEMPT = ("job", "token", "worker", "attempt", "first", "last")
MAXIMUM = 512 * 1024**2


def file(path, limit=MAXIMUM):
    require(
        path.resolve(strict=True) == path
        and path.is_file()
        and 0 < path.stat().st_size <= limit,
        "缺文件、链接或文件长度异常",
    )
    return path


def check_runtime(spec):
    require(
        sha(DRIVER) == spec["driver"] and sha(FUSION) == spec["fusion"],
        "安装的采集脚本或时序实现与调度端不匹配",
    )


def scene_plan(queue, project, frames, width, samples, denoise):
    base = plan_for(queue, project)
    data = dict(
        schema=3,
        parent=base["job"],
        driver=sha(DRIVER),
        fusion=sha(FUSION),
        width=width,
        samples=samples,
        denoise=denoise,
        ranges=[[f, f] for f in frames],
        **{key: base[key] for key in SOURCES},
    )
    plan = data | {"job": digest(data)}
    validate(plan)
    return plan


def validate(spec):
    require(
        type(spec) is dict
        and set(spec)
        == {
            "schema",
            "parent",
            "driver",
            "fusion",
            "width",
            "samples",
            "denoise",
            "ranges",
            "job",
            *SOURCES,
        }
        and type(spec["schema"]) is int
        and spec["schema"] == 3
        and type(spec["width"]) is int
        and spec["width"] in (320, 640, 1920, 3840)
        and type(spec["samples"]) is int
        and 1 <= spec["samples"] <= 512
        and type(spec["denoise"]) is bool
        and all(
            type(spec[key]) is str and re.fullmatch(leases.HASH, spec[key])
            for key in ("parent", "driver", "fusion", *SOURCES)
        )
        and spec["job"] == digest({k: v for k, v in spec.items() if k != "job"}),
        "底片任务格式或摘要不符",
    )
    frames = spec["ranges"]
    require(type(frames) is list and 1 <= len(frames) <= LENGTH, "空清单或超过全片")
    prev = 0
    for pair in frames:
        require(
            type(pair) is list
            and len(pair) == 2
            and type(pair[0]) is type(pair[1]) is int
            and prev < pair[0] == pair[1] <= LENGTH,
            "需递增、无重复、有效的单帧编号",
        )
        prev = pair[0]
    return frames


def manifest(db):
    spec = json.loads(db.execute("SELECT content FROM spec").fetchone()[0])
    validate(spec)
    return spec


def ticket_identity(spec, t):
    validate(spec)
    require(
        type(t) is dict
        and set(t) == set(ATTEMPT)
        and t["job"] == spec["job"]
        and type(t["token"]) is str
        and re.fullmatch(r"[0-9a-f]{32}", t["token"])
        and type(t["first"]) is type(t["last"]) is int
        and [t["first"], t["last"]] in spec["ranges"]
        and type(t["attempt"]) is int
        and t["attempt"] > 0,
        "任务、帧号或领取凭证异常",
    )
    leases._worker(t["worker"])
    return digest({"plan": spec, "ticket": t})


def assigned(db, spec, t):
    ticket_identity(spec, t)
    row = leases._current(db, t["worker"], t["token"])
    require(
        all(row[k] == t[k] for k in ("first", "last", "attempt")), "分片或领取次数不符"
    )
    return row


def copy_exact(src, dst, expected):
    src = file(src)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with src.open("rb") as stream, dst.open("xb") as out:
        shutil.copyfileobj(stream, out, 1024**2)
    require(sha(dst) == expected == sha(src), "源文件或传输内容已改变")


def checkout(folder, project, worker, dest, ttl):
    """An immutable directory and an out-of-band digest. No command or provider secrets."""
    require(
        dest.parent.resolve(strict=True) == dest.parent
        and not dest.exists()
        and not dest.is_symlink(),
        "目标目录已占用或路径重定向",
    )
    with leases._transaction(folder) as (db, _, _now):
        spec = manifest(db)
    check_runtime(spec)
    guard(
        dest.parent,
        RESERVE + sum(file(project / r).stat().st_size for r in SOURCES.values()),
        dest.parent.stat().st_dev,
    )
    item = leases.claim(folder, worker, ttl)
    if item is None:
        return None
    t = {k: item[k] for k in ATTEMPT}
    try:
        pin = ticket_identity(spec, t)
        dest.mkdir(mode=0o700)
        for k, r in SOURCES.items():
            copy_exact(project / r, dest / r, spec[k])
        with leases._transaction(folder) as (db, _, _now):
            assigned(db, spec, t)
            write(dest / "ticket.json", {"plan": spec, "ticket": t})
        return {
            "pin": pin,
            "frame": t["first"],
            "attempt": t["attempt"],
            "until_ns": item["until_ns"],
            "signed_off": False,
        }
    except (ValueError, OSError, KeyError):
        try:
            leases.release(folder, worker, t["token"])
        except ValueError:
            pass
        raise


def unpack(source, pin):
    brief = read(file(source / "ticket.json", 1024**2))
    spec, t = brief["plan"], brief["ticket"]
    require(
        set(brief) == {"plan", "ticket"} and pin == ticket_identity(spec, t),
        "请单独比对发件方的任务摘要",
    )
    return spec, t


def checked_source(folder, spec):
    check_runtime(spec)
    for key, r in SOURCES.items():
        require(sha(file(folder / r)) == spec[key], "交接工程、帧表或物理缓存不一致")


def run_frame(source, pin, dest, blender="blender", timeout=7200):
    """Use only trusted local installations. Caller supplies the pinned source, never a script."""
    spec, t = unpack(source, pin)
    checked_source(source, spec)
    require(
        not dest.exists() and dest.parent.resolve(strict=True) == dest.parent,
        "需新结果目录",
    )
    f = t["first"]
    job, size = cg_archive.plan(
        source,
        dest,
        spec["blend"],
        f,
        f,
        spec["width"],
        spec["samples"],
        shutil.disk_usage(dest.parent).free,
        spec["denoise"],
    )
    guard(dest.parent, size["two_copies_bytes"], job["device"])
    dest.mkdir(mode=0o700)
    native = dest / "native"
    native.mkdir()
    write(native / "input.json", job)
    start = time.monotonic()
    with exclusive(dest), (dest / "capture.log").open("xb") as log:
        run_child(
            [
                "nice",
                "-n",
                "19",
                blender,
                "-b",
                "--factory-startup",
                "--disable-autoexec",
                "--offline-mode",
                "-noaudio",
                source / SOURCES["blend"],
                "-t",
                "1",
                "--python-exit-code",
                "2",
                "-P",
                DRIVER,
                "--",
                native,
            ],
            check=True,
            stdout=log,
            stderr=-2,
            timeout=timeout,
        )
    checked_source(source, spec)
    require(unpack(source, pin) == (spec, t), "渲染过程中任务单有变化")
    evidence = inspect_native(native, spec, t)
    reply = {
        "ticket": t,
        "pin": pin,
        "native": evidence,
        "seconds": time.monotonic() - start,
    }
    write(dest / "response.json", reply)
    return {
        "frame": f,
        "seconds": reply["seconds"],
        "result": digest(reply),
        "signed_off": False,
    }


def inspect_native(folder, spec, t):
    f = t["first"]
    inp = file(folder / "input.json", 65536)
    job = read(inp)
    require(type(job["device"]) is int and job["device"] >= 0, "任务卷标识无效")
    data = dict(
        width=spec["width"],
        height=spec["width"] * 9 // 16,
        first=f,
        last=f,
        device=job["device"],
        floor=RESERVE + spec["width"] ** 2 * 20,
        **{
            k: spec[k]
            for k in ("blend", "map", "physics", "samples", "denoise", "driver")
        },
    )
    expected = data | {"id": digest(data)}
    require(digest(expected) == digest(job), "采集设置与已派任务不一致")
    rec = file(folder / f"{f:04}.json", 65536)
    info = read(rec)
    exr = file(folder / f"{f:04}.exr", spec["width"] ** 2 * 20 + 2**20)
    require(
        info["job"] == job["id"]
        and info["engine"] == "CYCLES"
        and info["device"] == "CPU"
        and type(info["frame"]) is int
        and info["frame"] == f
        and type(info["samples"]) is int
        and info["samples"] == job["samples"]
        and info["camera"] == NAMES[moment(f)[0]]
        and type(info["shutter"]) in (float, int)
        and abs(info["shutter"] - shutter_for(f)) <= 1e-5
        and type(info["blender"]) is str
        and 0 < len(info["blender"]) <= 64
        and sha(exr) == info["native"],
        "原生底片、帧号、相机或快门不符",
    )
    return {src.name: sha(src) for src in (inp, rec, exr)}


def reply_ticket(spec, reply, pin):
    require(
        type(reply) is dict
        and set(reply) == {"ticket", "pin", "native", "seconds"}
        and digest(reply) == pin
        and type(reply["seconds"]) in (int, float)
        and math.isfinite(reply["seconds"])
        and reply["seconds"] > 0
        and reply["pin"] == ticket_identity(spec, reply["ticket"]),
        "回传摘要或派工单不符",
    )
    return reply["ticket"]


def check_copy(path, spec, reply):
    t = reply["ticket"]
    require(
        inspect_native(path / "native", spec, t) == reply["native"], "底片或回执已变动"
    )
    for name in ("index.json", "records.json", f"{t['first']:04}.exr"):
        file(path / "archive" / name)
    return cg_grade.verify(path)["native"][0]["pixel"]


def verify_received(folder, spec, row):
    token = row["token"]
    path, _ = leases._artifact(folder, token, row["sha"])
    reply = read(file(path, 65536))
    t = reply_ticket(spec, reply, row["sha"])
    require(all(t[k] == row[k] for k in ATTEMPT if k != "job"), "回传不属此分片")
    return check_copy(folder / ("frame-" + token), spec, reply)


def prepare(stage, native, spec, reply):
    import OpenEXR as exr

    from frametrace.cg_negative import window

    t = reply["ticket"]
    require(inspect_native(native, spec, t) == reply["native"], "返回清单不匹配")
    for name, expected in reply["native"].items():
        copy_exact(native / name, stage / "native" / name, expected)
    with exr.File(
        str(stage / "native" / f"{t['first']:04}.exr"), header_only=True, num_threads=1
    ) as x:
        require(
            len(x.parts) == 1
            and window(x.header()) == (spec["width"], spec["width"] * 9 // 16),
            "分片底片尺寸或层数有误",
        )
    cg_archive.import_native(
        stage / "native", stage / "archive", read(stage / "native/input.json")
    )
    return check_copy(stage, spec, reply)


def audit(source, source_pin, result, result_pin, scratch):
    """Read-only offline evidence even after expiration. Never count as a received shard."""
    spec, t = unpack(source, source_pin)
    checked_source(source, spec)
    reply = read(file(result / "response.json", 65536))
    require(reply_ticket(spec, reply, result_pin) == t, "不是本次交接的回传")
    guard(
        scratch, RESERVE + 4 * (spec["width"] ** 2 * 20 + 2**20), scratch.stat().st_dev
    )
    with tempfile.TemporaryDirectory(dir=scratch) as tmp:
        pixel = prepare(Path(tmp) / "prepared", result / "native", spec, reply)
    return {
        "job": spec["job"],
        "frame": t["first"],
        "result": result_pin,
        "pixel": pixel,
        "enrolled": False,
        "independent": False,
        "signed_off": False,
    }


def accept(folder, result, pin):
    """Validate off-lock; publish only if the same lease is still live under the lock."""
    reply = read(file(result / "response.json", 65536))
    with leases._transaction(folder) as (db, _, _now):
        spec = manifest(db)
        t = reply_ticket(spec, reply, pin)
        row = assigned(db, spec, t)
        require(row["sha"] in (None, pin), "同一派工回传不同内容")
    native = result / "native"
    require(inspect_native(native, spec, t) == reply["native"], "回传底片与清单不符")
    token = t["token"]
    frame = folder / ("frame-" + token)
    incoming = folder / "incoming"
    require(
        incoming.resolve(strict=True) == incoming and incoming.is_dir(),
        "回传目录被替换",
    )
    receipt = incoming / (token + ".bin")
    summary = {
        "frame": t["first"],
        "worker": t["worker"],
        "attempt": t["attempt"],
        "result": pin,
        "signed_off": False,
    }
    if row["sha"] is not None:
        return summary | {"repeated": True, "pixel": verify_received(folder, spec, row)}
    guard(folder, RESERVE + 4 * (spec["width"] ** 2 * 20 + 2**20), folder.stat().st_dev)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "prepared"
        pixel = prepare(stage, native, spec, reply)
        payload = Path(tmp) / "receipt"
        payload.write_text(
            json.dumps(reply, sort_keys=True, allow_nan=False, separators=(",", ":"))
        )
        require(sha(payload) == pin, "回执摘要改变")
        with leases._transaction(folder) as (db, job, _now):
            require(job == spec["job"], "派工库已改变")
            row = assigned(db, spec, t)
            require(row["sha"] in (None, pin), "同一派工回传不同内容")
            # Resume after interruption between either rename and SQLite commit.
            if frame.exists() or frame.is_symlink() or row["sha"]:
                require(check_copy(frame, spec, reply) == pixel, "存档冲突")
            else:
                stage.rename(frame)
            require(incoming.resolve(strict=True) == incoming, "回传目录被替换")
            if not receipt.exists() and not receipt.is_symlink() and not row["sha"]:
                payload.rename(receipt)
            leases._artifact(folder, token, pin)
            require(row["sha"] or time.time_ns() < row["until_ns"], "派工已过期")
            db.execute(
                "UPDATE parts SET sha=?,until_ns=NULL WHERE token=?", (pin, token)
            )
        return summary | {"repeated": row["sha"] is not None, "pixel": pixel}


def manage(folder, source, pin, ttl=None):
    spec, t = unpack(source, pin)
    with leases._transaction(folder) as (db, job, _now):
        require(job == spec["job"], "派工不属于此队列")
        assigned(db, spec, t)
    args = (folder, t["worker"], t["token"])
    return leases.release(*args) if ttl is None else leases.renew(*args, ttl)


def main():
    import argparse

    from frametrace.cg_reel import bound
    from frametrace.cg_render import checked_volume

    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    for cmd in (
        "init",
        "checkout",
        "work",
        "renew",
        "release",
        "accept",
        "audit",
        "check",
    ):
        q = sub.add_parser(cmd)
        if cmd != "work":
            q.add_argument("folder", type=Path)
        if cmd == "init":
            q.add_argument("queue", type=Path)
            q.add_argument("--frames", nargs="+", type=int, required=True)
            q.add_argument("--width", type=int, default=320)
            q.add_argument("--samples", type=int, default=2)
            q.add_argument("--denoise", action="store_true")
        if cmd in ("init", "checkout"):
            q.add_argument("project", type=Path)
        if cmd in ("checkout", "renew"):
            q.add_argument("--ttl", type=int, default=3600)
        if cmd == "checkout":
            q.add_argument("worker")
        if cmd in ("work", "renew", "release"):
            q.add_argument("source", type=Path)
            q.add_argument("--pin", required=True)
        if cmd in ("work", "checkout"):
            q.add_argument("dest", type=Path)
            q.add_argument("--volume-profile", type=Path)
        if cmd == "work":
            q.add_argument("--blender", default="blender")
        if cmd == "audit":
            q.add_argument("source", type=Path)
            q.add_argument("--source-pin", required=True)
        if cmd in ("accept", "audit"):
            q.add_argument("result", type=Path)
            q.add_argument("--pin", required=True)
    a = p.parse_args()
    root = checked_volume()
    if hasattr(a, "folder"):
        folder = a.folder
        require(
            folder.resolve() == folder
            and (not root or root / "projects" in folder.parents),
            "调度目录须为项目下独立绝对路径",
        )
    if hasattr(a, "dest"):
        if a.volume_profile:
            require(
                root
                and root / "projects" in a.volume_profile.resolve(strict=True).parents,
                "卷绑定须来自工作盘",
            )
            archive, device = bound(a.volume_profile)
            require(
                a.dest.parent == archive and archive.stat().st_dev == device,
                "输出目录与绑定不符",
            )
        elif root:
            require(
                root / ("render" if a.action == "work" else "projects")
                in a.dest.resolve().parents,
                "必须使用对应外盘目录",
            )
    if a.action == "init":
        out = leases.initialize(
            folder,
            scene_plan(a.queue, a.project, a.frames, a.width, a.samples, a.denoise),
        )
    elif a.action == "checkout":
        out = checkout(folder, a.project, a.worker, a.dest, a.ttl)
    elif a.action == "work":
        out = run_frame(a.source, a.pin, a.dest, a.blender)
    elif a.action == "audit":
        out = audit(a.source, a.source_pin, a.result, a.pin, folder)
    elif a.action == "accept":
        out = accept(folder, a.result, a.pin)
    elif a.action in ("renew", "release"):
        out = manage(folder, a.source, a.pin, getattr(a, "ttl", None))
    else:
        out = leases.status(folder, verify=True)
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
