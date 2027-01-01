"""Offline assembly workbench. Data files and review packages stay on the verified drive."""

import argparse
import json
from pathlib import Path

from frametrace import cg_assembly_next_check as safety
from frametrace import cg_assembly_next_handoff as handoff
from frametrace import cg_assembly_next_reopen as cache
from frametrace import cg_assembly_next_view as view
from frametrace.cg_assembly_next import Scene, fixture, parse_bom
from frametrace.cg_render import checked_volume
from frametrace.industrial_review.common import fields, need, number


def query(scene, job):
    kind = job["operation"]
    options = job["options"]
    actions = {
        "check": lambda: safety.clashes(scene, **options),
        "fit": lambda: safety.fit(**options),
        "stack": lambda: safety.chain(**options),
        "align": lambda: safety.alignment(scene, **options),
        "seat": lambda: safety.seat(scene, **options),
        "point": lambda: scene.relative(**options),
        "quantity": lambda: scene.bom(**options),
        "mass": lambda: scene.mass(**options),
        "cut": lambda: view.section(
            scene.bodies[options["part"]], options["normal"], options["offset"]
        ),
        "window": lambda: view.window(scene, **options),
        "explode": lambda: view.explode(scene, **options),
        "visible": lambda: view.visible(scene, **options),
        "pick": lambda: view.Picker(scene).query(
            options["origin"],
            options["direction"],
            include=set(
                view.visible(scene, options.get("isolate"), options.get("hidden", []))
            ),
            limit=options.get("limit", 64),
        ),
        "motion": lambda: safety.travel(
            scene.bodies[options["a"]],
            scene.bodies[options["b"]],
            options["da"],
            options["db"],
        ),
    }
    fields(job, "operation options")
    need(kind in actions and type(options) is dict, "未知查询")
    if kind == "cut":
        fields(options, "part normal offset")
    if kind == "motion":
        fields(options, "a b da db")
    return {
        "operation": kind,
        "scene": scene.pin,
        "result": actions[kind](),
        "signed_off": False,
    }


def outline(scene, path, z=0):
    """One registered top section, original engineering coordinates, no raster dependencies."""
    number(z)
    bounds = scene.bounds[scene.order[0]]
    x, y, _, r, t, _ = bounds
    check = safety.clashes(scene)
    conflicts = {k for row in check["issues"] for k in row["pair"]}
    width, height = r - x, t - y
    scale = max(width, height) / 1500
    with path.open("x", encoding="utf-8") as f:
        f.write(
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1400" viewBox="{x - scale * 10} {-t - scale * 10} {width + scale * 20} {height + scale * 20}" style="background:#13202d"><title>Nominal envelopes · Z {z} mm · {scene.revision}</title><style>polygon:hover{{fill:#ffe2a3}}</style>'
        )
        for name, b in scene.bodies.items():
            try:
                loop = view.section(b, [0, 0, 1], z)
            except ValueError:
                continue
            if loop:
                coords = " ".join(f"{a:.8g},{-b:.8g}" for a, b, _ in loop)
                color = (
                    "#ee735b"
                    if name in conflicts
                    else "#60cabc"
                    if check["complete"]
                    else "#d1af61"
                )
                f.write(
                    f'<polygon points="{coords}" fill="{color}" stroke="#13202d" stroke-width="{scale * 0.7}"><title>{name} · {scene.nodes[name]["part"]}</title></polygon>'
                )
        f.write("</svg>")


def execute(job, base, dest):
    """All path-like inputs are local, read-only relative references beneath the job folder."""

    def source(key):
        path = base / job[key]
        need(
            base in path.parents
            and path.resolve() == path
            and not Path(job[key]).is_absolute(),
            "请指定同目录下的相对路径",
        )
        return path

    def load(key):
        return cache._load(source(key))

    def scene(key="scene"):
        return Scene(load(key))

    def save(name, data):
        cache._persist(dest / name, data)

    op = job["action"]
    dest.mkdir(mode=0o700)
    if op == "benchmark":
        result = [view.benchmark(mixed=m) for m in (False, True)]
        save("benchmark.json", result)
        return result
    if op == "example":
        current = Scene(fixture(**job["options"]))
    elif op == "csv":
        f = source("csv")
        need(f.stat().st_size <= 8 * 1024**2, "BOM 太大")
        current = Scene(load("catalog") | {"nodes": parse_bom(f.read_bytes())})
    elif op == "check":
        current = scene()
    elif op == "query":
        result = query(scene(), job["query"])
        save("answer.json", result)
        return result
    elif op == "edit":
        before = scene()
        current = cache.edit(before, job["patch"])
        save("delta.json", cache.delta(before, current))
        if "selected" in job:
            save("selection.json", cache.rebind(before, current, job["selected"]))
    elif op == "compare":
        before, current = scene("base"), scene()
        save("delta.json", cache.delta(before, current))
        save(
            "changes.json",
            safety.changes(safety.clashes(before), safety.clashes(current)),
        )
    elif op == "merge":
        current = cache.merge(
            scene("base"), scene("left"), scene("right"), job["revision"]
        )
    elif op == "rollback":
        current = cache.rollback(scene(), source("cache"), job["pin"], job["revision"])
    elif op == "restore":
        current = cache.restore(source("cache"), job["pin"])
    elif op == "export":
        pin = handoff.bundle(scene(), dest / "package")
        save("pin.json", {"manifest_sha256": pin})
        return {"manifest_sha256": pin}
    elif op in ("reopen", "comments"):
        current = handoff.reopen(source("package"), job["pin"])
        if op == "comments":
            save(
                "comments.json", handoff.handback(current, job["pin"], load("feedback"))
            )
    elif op == "evidence":
        current = scene()
        proof = handoff.evidence(current, load("checklist"), source("originals"))
        save("evidence.json", proof)
        save(
            "tiers.json",
            handoff.tiers(current, proof, [source("image")] if "image" in job else []),
        )
    else:
        raise ValueError("未知任务")
    result = handoff.report(current)
    save("assembly.json", current.data)
    save("report.json", result)
    with (dest / "parts.csv").open("xb") as f:
        f.write(handoff.bom_csv(current))
    if "section_z_mm" in job:
        outline(current, dest / "section.svg", job["section_z_mm"])
    if op in ("edit", "example", "check", "csv"):
        if op == "edit":
            cache.freeze(dest / "blocks", before)
        saved = cache.freeze(dest / "blocks", current)
        check = cache.restore(dest / "blocks", saved["pin"])
        need(check.bounds == current.bounds, "快照重建不一致")
        save("snapshot.json", saved)
    return {
        "scene": current.pin,
        "instances": len(current.bodies),
        "issues": len(result["clashes"]["issues"]),
        "complete": result["clashes"]["complete"],
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job", type=Path)
    cli.add_argument("out", type=Path)
    a = cli.parse_args()
    root = checked_volume() / "projects"
    for p in (a.job, a.out):
        need(root in p.parents and p.resolve() == p, "输入和输出应使用外盘项目绝对路径")
    result = execute(cache._load(a.job), a.job.parent, a.out)
    print(json.dumps(result, allow_nan=False, ensure_ascii=False))


if __name__ == "__main__":
    main()
