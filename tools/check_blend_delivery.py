"""Opt-in native round trip using a new local flange. No customer or external inputs."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from frametrace import blend_bundle
from frametrace.blend_takeover import ARCHIVE
from frametrace.production import need
from frametrace.store import Store
from frametrace.studio_ops import v301
from frametrace.workbench import checked, execute
from tools.reopen_blend import main as receive


def deliver(folder):
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        store = Store(tmp, build_samples=False)
        try:
            pid = store.listing()[0]["pid"]
            store.submit(pid, 1).result()
            run = execute(
                store,
                pid,
                1,
                "v301",
                {"mode": v301.BUILD, "label": "FT-001", "consent": True},
                {},
                {"v301": v301},
            )
            for name in (ARCHIVE, "receipt.json", "scene.json", "studio.blend"):
                (folder / name).write_bytes(checked(store, run, name).read_bytes())
        finally:
            store.close()


def controls(folder, raw):
    files = blend_bundle.members(raw)
    expected = json.loads((folder / "receipt.json").read_bytes())["manifest_sha256"]
    rows = []
    for path in sorted(files.keys() - {blend_bundle.INDEX}):
        for fault in ["missing", "mismatch"]:
            broken = files.copy()
            if fault == "missing":
                del broken[path]
            else:
                broken[path] = broken[path] + b"x"
            candidate = blend_bundle.pack(broken)
            _, fail, _ = blend_bundle.read(candidate, expected)
            need(
                fail["state"] == "blocked"
                and fail[fault] == [path]
                and len(fail["issues"]) == 1,
                f"差异定位失败 {path}",
            )
            restored, report, index = blend_bundle.read(candidate, expected, raw)
            need(
                report["ok"]
                and blend_bundle.pack({**restored, blend_bundle.INDEX: index}) == raw,
                f"按摘要恢复失败 {path}",
            )
            rows.append(
                {
                    "name": path,
                    "fault": fault,
                    "blocked": True,
                    "restored_byte_identical": True,
                }
            )
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    folder = parser.parse_args().out.resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    deliver(folder)
    # Sender database and source paths no longer exist at this point.
    archive = folder / ARCHIVE
    raw = archive.read_bytes()
    faults = controls(folder, raw)
    flags = ["--receipt", str(folder / "receipt.json")]
    need(
        receive(["reopen", str(archive), *flags, "--out", str(folder / "receiver")])
        == 0,
        "离线复开失败",
    )
    edited = folder / "edited"
    need(
        receive(
            ["edit", str(archive), *flags, "--out", str(edited), "--label", "FT-002"]
        )
        == 0,
        "离线标签修改失败",
    )
    before, after = [
        json.loads((f / "scene.json").read_bytes()) for f in (folder, edited)
    ]
    need(
        before["label"] == "FT-001"
        and after["label"] == "FT-002"
        and {**before, "label": "FT-002"} == after
        and archive.read_bytes() == raw,
        "改标后出现附加变化",
    )
    evidence = {
        "synthetic": True,
        "single_host": True,
        "independent_acceptance": False,
        "camera_count": len(after["cameras"]),
        "original_sha256": blend_bundle.digest(raw),
        "edited_sha256": blend_bundle.digest((edited / ARCHIVE).read_bytes()),
        "faults": faults,
    }
    (folder / "control.json").write_bytes(blend_bundle.encode(evidence))
    print(f"同机复开和另存完成，检出并复原 {len(faults)} 项文件变体")


if __name__ == "__main__":
    main()
