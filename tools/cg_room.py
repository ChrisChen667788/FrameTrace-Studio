"""Build an offline, evidence-bound screening room, or verify independent receipts."""

import argparse
import base64
import json
from pathlib import Path

from frametrace.cg_board import production_catalog
from frametrace.cg_cutcheck import native_tail
from frametrace.cg_gate import check, envelope, load_strict, packet, verify_reviews
from frametrace.cg_proof import plan_for, prefix, summary
from frametrace.cg_render import checked_volume, digest, read, write
from frametrace.fusion import CUTS, sha

UI = Path(__file__).resolve().parents[1] / "client/public/cg"


def rebuild(root, proof_dir, queue, project):
    plan = plan_for(queue, project)
    proof = read(proof_dir / "proof.json")
    records, clips = prefix(queue, plan, proof["sealed"])
    native = []
    for (a, b), (filename, checksum) in zip(plan["ranges"], clips):
        if b + 1 in CUTS and b > a:
            data = native_tail(queue / filename, checksum, b - a + 1)
            native.append({"frame": b, "source": checksum, **data})
    obj = packet(root, proof_dir, plan, native)
    check(
        obj["proof"] == digest(proof)
        and proof["clip_list_sha256"] == digest(clips)
        and {k: v for k, v in proof.items() if k != "proxy"}
        == summary(plan, records, proof["frames"], clips),
        "复核资料与原片段不一致",
    )
    check(
        [r["frame"] for r in records] == [r["frame"] for r in proof["frames"]],
        "原帧与帧表不符",
    )
    return obj, proof


def publish(root, folder, bundle, proof):
    payload = envelope(bundle, proof)
    path = folder / "cycles.mp4"
    video = path.relative_to(root).as_posix()
    check(not path.is_symlink() and sha(path) == bundle["movie"], "剪辑版本已变化")
    links = [
        ["静音代理", video],
        ["解码报告", (folder / "proof.json").relative_to(root).as_posix()],
        ["帧末异常对照", (folder / "boundary.jpg").relative_to(root).as_posix()],
        ["快门与缓存实验", "review/boundary/index.html"],
        ["首镜 4K 原片 · 有声", "review/uhd/inspection-uhd.mp4"],
        ["切点 10 位检查", "review/cuts/inspection.json"],
        ["实拍核对", "optics/实拍核对.html"],
        ["筒体材质对照", "optics/match/index.html"],
        ["复听第 11 句", "voice/check-original/index.html"],
        ["AgX 监看", "exr/agx/monitor.png"],
        ["ACES 2.0 监看", "exr/aces/monitor.png"],
        ["标准监看", "exr/standard/monitor.png"],
        ["带声审片", (folder / "sound.mp4").relative_to(root).as_posix()],
        ["复核包", "packet.json"],
    ]
    data = {
        "payload": payload,
        "rows": production_catalog(),
        "links": [
            [k, v]
            for k, v in links
            if (root / v).is_file()
            and not (root / v).is_symlink()
            or v == "packet.json"
        ],
    }
    # Embed only a short preview. file:// has no reliable fetch() permission.
    if path.stat().st_size <= 32 * 1024**2:
        data["media"] = base64.b64encode(path.read_bytes()).decode("ascii")
    page = (
        (UI / "production.html")
        .read_text()
        .replace(
            '<link rel="stylesheet" href="production.css">',
            "<style>" + (UI / "production.css").read_text() + "</style>",
        )
    )
    content = json.dumps(data, ensure_ascii=True, allow_nan=False).replace(
        "<", r"\u003c"
    )
    page = page.replace(
        '<script src="production.js"></script>',
        "<script>window.ftRoom="
        + content
        + ";\n"
        + (UI / "production.js").read_text()
        + "</script>",
    )
    out = root / "复核台.html"
    tmp = out.with_suffix(".partial")
    with tmp.open("x") as f:
        f.write(page)
    write(root / "packet.json", payload)
    tmp.replace(out)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["build", "verify"])
    for k in ["root", "proof", "queue", "project"]:
        p.add_argument(k, type=Path)
    p.add_argument("--roster", type=Path)
    p.add_argument("--reviews", type=Path)
    a = p.parse_args()
    volume = checked_volume()
    if volume and (
        volume / "projects" not in a.root.resolve().parents
        or volume / "render" not in a.queue.resolve().parents
        or volume / "projects" not in a.project.resolve().parents
    ):
        p.error("请在项目盘上操作")
    root = a.root.resolve()
    folder = a.proof.resolve()
    check(root in folder.parents, "报告不在此复核项目中")
    bundle, proof = rebuild(root, folder, a.queue, a.project)
    if a.action == "build":
        print(publish(root, folder, bundle, proof), bundle["id"])
    else:
        if not a.roster or not a.reviews:
            p.error("需要指定外部名册与回执目录")
        check(envelope(bundle, proof) == read(root / "packet.json"), "离线复核包有变化")
        print(
            json.dumps(
                verify_reviews(bundle, a.reviews, load_strict(a.roster)),
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    main()
