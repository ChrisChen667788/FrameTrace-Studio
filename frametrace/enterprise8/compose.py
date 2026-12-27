"""Conservative moving rectangular masks and revision-safe replacement with explicit rollback."""

from PIL import ImageDraw
import math, hashlib, os, tempfile
from ..production import need, seq, fingerprint
from ..studio_ops.v500 import code
from ..egress8 import sources, inspect
from ..projects import Project, validate_change
from ..workbench import unpack, checked
from .collab import check_project


def lock_tracks(items, w, h, n):
    tracks = {}
    for item in seq(items, 64) if items != [] else []:
        tag = code(item["id"])
        need(tag not in tracks, "语义区域标识重复")
        points = seq(item["keys"], n)
        need(len(points) > 1, "每条保护区至少需要首尾两个关键帧")
        prev = -1
        for k in points:
            need(
                type(k) == list and len(k) == 5 and all(type(x) == int for x in k),
                "关键帧使用 [帧号,左,上,右,下]",
            )
            frame, x0, y0, x1, y1 = k
            need(
                prev < frame < n and 0 <= x0 < x1 <= w and 0 <= y0 < y1 <= h,
                "保护范围越界或帧号逆序",
            )
            prev = frame
        need(points[0][0] == 0 and points[-1][0] == n - 1, "每条轨道须覆盖完整帧区间")
        tracks[tag] = points

    def apply(mask, frame):
        if not tracks:
            return mask
        out = mask.copy()
        draw = ImageDraw.Draw(out)
        for points in tracks.values():
            for a, b in zip(points, points[1:]):
                if a[0] <= frame <= b[0]:
                    u = (frame - a[0]) / (b[0] - a[0])
                    rect = [
                        (math.floor if i < 2 else math.ceil)(x + (y - x) * u)
                        for i, (x, y) in enumerate(zip(a[1:], b[1:]))
                    ]
                    rect[2] -= 1
                    rect[3] -= 1
                    draw.rectangle(rect, fill=255)
                    break
        return out

    return apply


def swap(store, pid, v, op, d):
    key = ("", code(pid), v)
    rid = code(d["rid"])
    need(op in ("apply", "restore"), "操作不支持")
    with store.tx() as db:
        row = db.execute(
            "select * from studio_run where pid=? and rid=? and op='x503'", (pid, rid)
        ).fetchone()
        need(row, "无对应候选")
    run = unpack(row)
    data = run["result"]["data"]
    need(d["approval"] == data["approval"], "候选签收不符")
    source = checked(store, run, "original.mp4")
    target = checked(store, run, "overlay.mp4")
    old, new = [hashlib.sha256(f.read_bytes()).hexdigest() for f in (source, target)]
    if op == "apply":
        need(v == run["v"], "请使用候选对应修订")
        contents = target
    else:
        contents = source
        old, new = new, old
    with store.tx() as db:
        project = check_project(db, key)
        need(
            not inspect(db, *sources(db, run)) and not inspect(db, [old, new], []),
            "候选授权失效",
        )
        shot = next((s for s in project.shots if s.id == data["shot"]), None)
        need(
            shot and not shot.locked and shot.asset == old + ".mp4",
            "原件已替换或时间线已锁定",
        )
        need(
            fingerprint(shot.model_dump(exclude={"asset"})) == data["context"],
            "镜头上下文已变化",
        )
        folder = store.root / pid / "assets"
        need(
            folder.is_dir()
            and not folder.is_symlink()
            and folder.resolve().is_relative_to(store.root),
            "素材路径错误",
        )
        original = folder / shot.asset
        need(
            original.is_file()
            and not original.is_symlink()
            and hashlib.sha256(original.read_bytes()).hexdigest() == old,
            "时间线原件变更",
        )
        dest = folder / (new + ".mp4")
        if not dest.exists():
            raw = contents.read_bytes()
            need(hashlib.sha256(raw).hexdigest() == new, "候选文件变更")
            with tempfile.NamedTemporaryFile(dir=folder) as tmp:
                tmp.write(raw)
                tmp.flush()
                os.link(tmp.name, dest)
        need(
            dest.is_file()
            and not dest.is_symlink()
            and hashlib.sha256(dest.read_bytes()).hexdigest() == new,
            "工程素材冲突",
        )
        updated = project.model_copy(deep=True)
        next(s for s in updated.shots if s.id == data["shot"]).asset = dest.name
        nv = store.save_tx(
            db,
            pid,
            v,
            validate_change(project, Project.model_validate(updated.model_dump())),
            op + " " + data["shot"] + " " + rid,
        )
        return dict(v=nv, shot=data["shot"], sha=new)
