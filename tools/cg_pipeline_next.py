"""Collate local assembly, simulation and editorial checks without implying common provenance."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from frametrace import cg_delivery_next as inv
from frametrace import cg_delivery_next_io as io
from frametrace.cg_assembly_next import Scene
from frametrace.cg_assembly_next_handoff import report
from frametrace.cg_edit_next import ledger, rate, signature
from frametrace.cg_edit_next_delivery import chapters, reopen, review, view_conflicts
from frametrace.cg_field import require
from frametrace.cg_render import RESERVE, checked_volume
from tools.cg_edit_next import _pack

# No executable review page is transferred. Its locally regenerated hash must match.
EDIT = {
    "timeline.json": ("timeline", "reference"),
    "sheet.csv": ("cuts", "reference"),
    "V1.edl": ("edl", "reference"),
    "subtitles.srt": ("srt", "reference"),
    "subtitles.vtt": ("vtt", "subtitle"),
    "chapters.vtt": ("chapters", "reference"),
    "voice.wav": ("voice", "narration"),
    "report.json": ("cut_report", "evidence"),
}


def assess(assembly, physics, timeline, cuts):
    require(
        physics["schema"] == "frametrace.cg.dynamics-window.1"
        and physics["signed_off"] is False
        and cuts["signed_off"] is False
        and cuts["revision"] == signature(timeline),
        "来源类型或剪辑修订不匹配",
    )
    views = view_conflicts(timeline, ledger(timeline)["V1"])
    require(views == cuts["source_view_conflicts"], "原机位与报告不一致")
    checks = {
        "collision": bool(assembly["clashes"]["issues"]),
        "incomplete": not assembly["clashes"]["complete"],
        "revision_conflict": bool(assembly["conflicts"]),
        "uncalibrated": physics["calibrated"] is not True,
        "unconverged": physics["time"]["convergence_proven"] is not True,
        "energy_open": physics["diagnostics"]["base"]["budget"][
            "physical_energy_closed"
        ]
        is not True,
        "torque_open": physics["diagnostics"]["base"]["budget"][
            "physical_torque_closed"
        ]
        is not True,
        "wrong_view": bool(views),
        "edit_gaps": bool(cuts["gaps"]),
        "voice_cues": bool(cuts.get("voice_caption_mismatch")),
        "rerender": bool(cuts["dirty_frames"]),
    }
    return {
        "issues": [key for key, v in checks.items() if v],
        "wrong_view_frames_inclusive": [
            [v["range"][0] + 1, v["range"][1]] for v in views
        ],
        "scope": "independent sources, local review only",
        "published": False,
        "signed_off": False,
    }


def collect(project, assembly, physics, edit, expected, dest):
    inv.clean_name(project)
    for folder in (assembly, physics.parent, edit):
        inv.real_root(folder)
    io.outside(dest, assembly, edit)
    timeline = _pack(edit, expected)
    fps = rate(timeline["fps"])
    end = max(c["stop"] for c in timeline["clips"])
    manifest = io.read(edit / "manifest.json")
    require(
        signature(manifest) == expected
        and set(manifest) - set(EDIT) == {"review.html"},
        "剪辑包包含未知文件或已变更",
    )
    require(
        review(timeline).encode() == (edit / "review.html").read_bytes(),
        "复核页内容不匹配",
    )
    entries = {}

    def add(key, name, kind="evidence", inputs=()):
        entries[key] = {
            "path": name,
            "role": kind,
            "span": [1, end] if kind in inv.TIMED else None,
            "access": "local",
            "inputs": list(inputs),
            "until": None,
            "permit": None,
        }

    with io.destination(
        dest, RESERVE + sum(v["size"] for v in manifest.values()) + 3 * 32 * 1024**2
    ) as folder:
        stage = folder / "source"
        stage.mkdir(mode=0o700)
        # Source slips change the edit decisions but leave chapter boundaries intact.
        marks = {
            "fps": timeline["fps"],
            "chapters": [
                [c["start"], c["stop"], c.get("label", c["id"])]
                for c in ledger(timeline)["V1"]
            ],
        }
        io.write(stage / "marks.json", marks)
        add("marks", "marks.json")
        for name, item in manifest.items():
            if name == "review.html":
                continue
            key, kind = EDIT[name]
            io.copy(edit, name, stage / "edit" / name, item["sha256"])
            deps = [] if key in ("timeline", "voice", "vtt", "srt") else ["timeline"]
            if key == "chapters":
                require(
                    (stage / "edit" / name).read_bytes() == chapters(timeline).encode(),
                    "章节与实际切点不符",
                )
                deps = ["marks"]
            add(
                key,
                "edit/" + name,
                kind,
                deps,
            )
        io.write(stage / "edit" / "manifest.json", manifest)
        add("cut_manifest", "edit/manifest.json", "evidence", list(entries))
        model = io.read(assembly / "assembly.json")
        actual = report(Scene(model))
        require(
            io.encoded(actual) == io.encoded(io.read(assembly / "report.json")),
            "装配复算不一致",
        )
        sim = io.read(physics)
        checks = assess(actual, sim, timeline, io.read(stage / "edit" / "report.json"))
        for key, value, deps in [
            ("assembly", model, []),
            ("assembly_check", actual, ["assembly"]),
            ("physics", sim, []),
            ("checks", checks, ["assembly_check", "physics", "cut_report"]),
        ]:
            io.write(stage / (key + ".json"), value)
            add(key, key + ".json", "evidence", deps)
        doc = inv.freeze(
            stage,
            {
                "project": project,
                "fps": [fps.numerator, fps.denominator],
                "length": end,
                "items": entries,
            },
        )
        io.write(folder / "snapshot.json", doc)
    return {**checks, "snapshot": doc["id"], "items": len(entries)}


def check_cut(root, expected):
    """Recompute the presentation locally and check every byte against an out-of-band pin."""
    folder = inv.real_root(root / "edit")
    manifest = io.read(folder / "manifest.json")
    require(
        signature(manifest) == expected
        and set(manifest) - set(EDIT) == {"review.html"},
        "剪辑清单不符",
    )
    require(
        {x.name for x in folder.iterdir()}
        == (set(manifest) - {"review.html"}) | {"manifest.json"},
        "剪辑文件清单不匹配",
    )
    files = {}
    for name in set(manifest) - {"review.html"}:
        src = folder / name
        require(
            src.is_file()
            and src.resolve() == src
            and src.stat().st_size <= 96 * 1024**2,
            "剪辑文件无效",
        )
        files[name] = src.read_bytes()
    timeline = io.read(folder / "timeline.json")
    files["review.html"] = review(timeline).encode()
    return reopen(files, manifest, expected)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] == "--check-cut":
        require(len(args) == 3, "--check-cut 还原根目录 原始剪辑清单摘要")
        timeline = check_cut(Path(args[1]), args[2])
        print(json.dumps({"revision": signature(timeline), "signed_off": False}))
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    for name in ("assembly", "assessment", "editorial"):
        parser.add_argument(name, type=Path)
    parser.add_argument("editorial_digest")
    parser.add_argument("out", type=Path)
    a = parser.parse_args(argv)
    root = checked_volume()
    require(root and root / "projects" in a.out.parents, "写入已绑定工程卷")
    print(
        json.dumps(
            collect(
                a.project,
                a.assembly,
                a.assessment,
                a.editorial,
                a.editorial_digest,
                a.out,
            )
        )
    )


if __name__ == "__main__":
    main()
