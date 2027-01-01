"""Portable review packages. No workflow can issue an approval or verify real-world identity."""

import csv
import io
import re
import unicodedata
from datetime import date
from pathlib import Path

from .advisor.plant import plant_review
from .cg_assembly_next import Scene
from .cg_assembly_next_check import clashes, clusters
from .cg_assembly_next_reopen import _hash, _load, _persist
from .fusion import sha
from .industrial_review.common import digest, fields, ident, items, need

ROLES = ("author", "reviewer", "inspector")
TIERS = ("appearance", "engineering", "manufacturing")


def guarded(form):
    fields(form, "author reviewer drawing_sha256 inspection_sha256 features readings")
    for f in items(form["features"], 300):
        fields(f, "id lower_mm upper_mm")
    for r in items(form["readings"], 300):
        fields(r, "id measured_mm uncertainty_mm certificate")
    return plant_review(form)


def independent(people):
    fields(people, "author reviewer inspector")
    keys = [unicodedata.normalize("NFKC", ident(people[k])).casefold() for k in ROLES]
    return len(set(keys)) == 3


def documents(directory, manifest):
    """Verify original bytes and reject duplicate originals, including renamed aliases."""
    need(directory.is_dir() and not directory.is_symlink(), "原件目录无效")
    seen = set()
    remaining = 512 * 1024**2
    names = {}
    for item in items(manifest, 350):
        fields(item, "id file sha256")
        path = item["file"]
        key = ident(item["id"])
        need(
            key not in names
            and isinstance(path, str)
            and re.fullmatch("[A-Za-z0-9_-]{1,80}[.](pdf|png|step|csv|json)", path),
            "凭证键重复或路径异常",
        )
        src = directory / path
        need(
            src.is_file()
            and not src.is_symlink()
            and 0 < src.stat().st_size <= 128 * 1024**2,
            "缺少原件或文件异常",
        )
        remaining -= src.stat().st_size
        need(remaining >= 0, "凭证总量超过 512 MiB")
        pin = sha(src)
        need(pin == _hash(item["sha256"]) and pin not in seen, "原件不符或重复")
        seen.add(pin)
        names[key] = pin
    return names


def cert_window(certificates, ids, on):
    moment = date.fromisoformat(on)
    indexed = {}
    for row in items(certificates, 300, 0):
        fields(row, "id start end")
        key = ident(row["id"])
        need(key not in indexed, "校准证书重复")
        first, last = map(date.fromisoformat, (row["start"], row["end"]))
        need(first <= last, "校准日期倒置")
        indexed[key] = (first, last)
    return {
        key: (
            "missing"
            if key not in indexed
            else "early"
            if moment < indexed[key][0]
            else "expired"
        )
        for key in sorted(ids)
        if key not in indexed or not indexed[key][0] <= moment <= indexed[key][1]
    }


def evidence(scene, packet, directory):
    """A revision-bound checklist only. Original file content still needs a person."""
    fields(packet, "scene reviewer_roles form certificates on documents")
    need(scene.pin == packet["scene"], "回读的装配修订已失效")
    people = packet["reviewer_roles"]
    source = packet["form"]
    need(
        independent(people)
        and all(people[k] == source[k] for k in ["author", "reviewer"]),
        "送审人员冲突",
    )
    pins = documents(directory, packet["documents"])
    report = guarded(source)
    need(pins.get("drawing") == source["drawing_sha256"], "图纸摘要未绑定")
    need("measurements" in pins and "drawing" in pins, "缺少计量原件")
    measuring = next(x for x in packet["documents"] if x["id"] == "measurements")
    need(measuring["file"].endswith(".json"), "量测原件需为结构化 JSON")
    readings = _load(directory / measuring["file"])
    need(
        readings
        == {
            "scene": scene.pin,
            "drawing": source["inspection_sha256"],
            "inspector": people["inspector"],
            "on": packet["on"],
            "readings": source["readings"],
        },
        "报告与原始量测不一致",
    )
    need(documents(directory, packet["documents"]) == pins, "复核期间凭据改变")
    ids = {row["certificate"] for row in source["readings"]}
    need(not ids & {"measurements", "drawing"}, "证书键与原件角色冲突")
    missing = sorted(ids - pins.keys())
    invalid = cert_window(packet["certificates"], ids, packet["on"])
    return {
        "scene": scene.pin,
        "checklist_complete": report["ready_for_review"]
        and not missing
        and not invalid,
        "features": report["features"],
        "missing_features": report["missing"],
        "extra_features": report["extra"],
        "missing_certificates": missing,
        "invalid_dates": invalid,
        "originals": pins,
        "certificate_verified": False,
        "identity_verified": False,
        "signed_off": False,
    }


def tiers(scene, checklist=None, images=()):
    """Independent readiness levels, each with visible missing evidence."""
    blockers = {k: [] for k in TIERS}
    if not images:
        blockers["appearance"].append("missing_frames")
    for p in images:
        need(isinstance(p, Path) and not p.is_symlink() and p.is_file(), "外观文件异常")
        from PIL import Image

        with Image.open(p, formats=["PNG"]) as image:
            need(
                image.width * image.height <= 16_777_216 and image.n_frames == 1,
                "预览规格异常",
            )
            image.verify()
    check = clashes(scene)
    if not check["complete"]:
        blockers["engineering"].append("budget")
    if check["issues"]:
        blockers["engineering"].append("envelope_contacts")
    if scene.conflicts():
        blockers["engineering"].append("mixed_drawing_revisions")
    if (
        not checklist
        or checklist.get("scene") != scene.pin
        or checklist.get("checklist_complete") is not True
    ):
        blockers["manufacturing"].append("incomplete_measurement_sources")
    blockers["manufacturing"].append("external_certification_required")
    return {
        k: {
            "pending": v,
            "state": "blocked" if v else "human_review",
            "approved": False,
        }
        for k, v in blockers.items()
    }


def bom_csv(scene):
    file = io.StringIO(newline="")
    out = csv.writer(file)
    out.writerow(["part", "drawing", "revision", "material", "quantity", "mass_kg"])
    for row in scene.bom(scene.order[0]):
        p = scene.parts[row["part"]]
        cells = [row["part"], p["drawing"], p["revision"], p["material"]]
        out.writerow([*cells, row["quantity"], format(row["mass_kg"], ".12g")])
    return file.getvalue().encode("utf-8-sig")


def report(scene):
    root = scene.order[0]
    c = clashes(scene)
    mass, center = scene.mass(root)
    return {
        "schema": "ft.assembly.review.1",
        "scene": scene.pin,
        "revision": scene.revision,
        "instances": len(scene.bodies),
        "mass_kg": mass,
        "centroid_mm": center,
        "inertia_kg_mm2": scene.inertia(root),
        "bounds_mm": list(scene.bounds[root]),
        "conflicts": scene.conflicts(),
        "clashes": c,
        "clusters": clusters(c["issues"]),
        "model": "homogeneous_obb",
        "signed_off": False,
        "independent_acceptance": False,
    }


FILES = ("scene.json", "summary.json", "bom.csv")


def bundle(scene, destination):
    need(digest(scene.data) == scene.pin, "装配已被原地改写")
    destination.mkdir(mode=0o700)
    _persist(destination / "scene.json", scene.data)
    _persist(destination / "summary.json", report(scene))
    with (destination / "bom.csv").open("xb") as f:
        f.write(bom_csv(scene))
    manifest = {
        "schema": "ft.assembly.bundle.1",
        "scene": scene.pin,
        "files": {key: sha(destination / key) for key in FILES},
        "signed_off": False,
    }
    _persist(destination / "manifest.json", manifest)
    return sha(destination / "manifest.json")


def reopen(folder, pin):
    need(
        not folder.is_symlink()
        and {p.name for p in folder.iterdir()} == set(FILES) | {"manifest.json"},
        "交接目录存在额外文件或缺件",
    )
    need(
        all(
            not p.is_symlink() and p.is_file() and p.stat().st_size <= 16 * 1024**2
            for p in folder.iterdir()
        ),
        "无效交接文件",
    )
    path = folder / "manifest.json"
    need(sha(path) == _hash(pin), "外部清单指纹不符")
    manifest = _load(path)
    expected = {key: sha(folder / key) for key in FILES}
    scene = Scene(_load(folder / "scene.json"))
    need(
        manifest
        == {
            "schema": "ft.assembly.bundle.1",
            "scene": scene.pin,
            "files": expected,
            "signed_off": False,
        },
        "目录原件已改变",
    )
    need(
        digest(_load(folder / "summary.json")) == digest(report(scene))
        and (folder / "bom.csv").read_bytes() == bom_csv(scene),
        "复算与交接内容不一致",
    )
    need(
        sha(path) == pin and all(sha(folder / k) == v for k, v in expected.items()),
        "复开期间文件变化",
    )
    return scene


def handback(scene, pin, packet):
    fields(packet, "bundle scene author reviewer findings")
    need(
        _hash(packet["bundle"]) == _hash(pin) and packet["scene"] == scene.pin,
        "意见引用旧版或错误交接包",
    )
    need(
        unicodedata.normalize("NFKC", ident(packet["author"])).casefold()
        != unicodedata.normalize("NFKC", ident(packet["reviewer"])).casefold(),
        "作者不可自审",
    )
    seen = set()
    result = []
    for row in items(packet["findings"], 2000):
        fields(row, "id instance tier severity note")
        key = ident(row["id"])
        need(
            key not in seen and row["instance"] in scene.nodes and row["tier"] in TIERS,
            "意见重复、错件或类型异常",
        )
        need(
            row["severity"] in ("block", "question", "cosmetic")
            and isinstance(row["note"], str)
            and 1 <= len(row["note"].strip()) <= 500,
            "意见内容异常",
        )
        seen.add(key)
        result.append({**row, "dependency": scene.keys[row["instance"]]})
    return {
        "packet_digest": digest(packet),
        "findings": result,
        "blocking": sum(r["severity"] == "block" for r in result),
        "identity_verified": False,
        "signed_off": False,
        "independent_acceptance": False,
    }
