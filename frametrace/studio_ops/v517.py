from ..production import *
import shutil

SPEC = spec(
    "工作区迁移体检",
    "核对本机工作区所有修订、草稿引用、生产清单和工坊成果。扫描期间避免修改。",
    toggle("deep", "深度校验文件摘要", True),
)


def run(ctx, d):
    root = ctx.store.root
    sizes = {}
    missing = set()

    def see(file, h=None):
        p = root / file
        if (
            p.is_symlink()
            or not p.resolve().is_relative_to(root)
            or not p.is_file()
            or (d["deep"] and h and digest(p) != h)
        ):
            missing.add(file)
        else:
            sizes[file] = p.stat().st_size

    with ctx.store.tx() as db:
        builds = db.execute(
            "select pid,v,body,status,report from revision left join build using(pid,v)"
        ).fetchall()
        history = db.execute("select pid,rid,files from studio_run").fetchall()
        drafts = db.execute(
            "select pid,data from desk_notes where type='draft'"
        ).fetchall()
        ok = db.execute("pragma quick_check").fetchone()[0] == "ok"

    def assets(pid, x):
        for name in [x.get("reference")] + [s.get("asset") for s in x.get("shots", [])]:
            if name:
                see(f"{pid}/assets/{name}", name[:64])

    for pid, v, body, status, report in builds:
        p = json.loads(body)
        assets(pid, p)
        if status != "ready":
            continue
        base = f"{pid}/{v}/"
        main = "movie.mp4" if p["kind"] == "film" else "model.step"
        h = json.loads(report)["sha256"]
        see(base + main, h if isinstance(h, str) else h[main])
        see(base + "bundle.zip")
        see(base + "sha256.json")
        if base + "sha256.json" not in missing:
            try:
                for name, expected in json.loads(
                    (root / (base + "sha256.json")).read_text()
                ).items():
                    see(base + name, expected)
            except (ValueError, AttributeError):
                missing.add(base + "sha256.json")
    for pid, rid, items in history:
        for f in json.loads(items):
            see(f"{pid}/studio/{rid}/{f['name']}", f["sha256"])
    for pid, data in drafts:
        assets(pid, json.loads(data)["data"])
    busy = sum(r["status"] in ("queued", "running") for r in builds)
    stats = dict(
        revisions=len(builds),
        checked=len(sizes),
        bytes=sum(sizes.values()),
        available=shutil.disk_usage(root).free,
        missing=sorted(missing),
        busy=busy,
        database_ok=ok,
        deep=d["deep"],
    )
    dump(ctx, "migration.json", stats)
    return result(
        f"{len(builds)} 个修订 · {len(sizes)} 件 · {len(missing)} 处异常",
        [{"需复查": x} for x in sorted(missing)[:200]],
        ["无法确认完整性，请先处理缺失、在途任务或校验模式"]
        if missing or not ok or busy or not d["deep"]
        else [],
        **stats,
    )
