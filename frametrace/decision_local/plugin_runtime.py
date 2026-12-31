"""Build a real Blender timeline, then reopen without the add-on and measure it."""

import json
import math
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from ..decision_next import check
from ..projects import Project
from .files import digest, emit
from .plugin_package import ENTRY, inspect_package


def plans(root, spec, files):
    from .migration import _load

    rows = []
    for name in spec["projects"]:
        path = "projects/" + name + ".json"
        project = Project.model_validate(_load(root, path, files[path]))
        if project.kind != "film":
            continue
        # Same provisional timing as studio_ops/n045 without a rendered master.
        shots = []
        for s in project.shots:
            estimate = math.ceil(len(s.narration) * 1440 / s.wpm) + s.lead + s.tail
            frames = s.window or max(72, min(1440, estimate))
            shots.append({"id": s.id, "frames": frames, "estimated": not s.window})
        rows.append(
            {"scene": f"FT.{len(rows) + 1:03}", "project": name, "shots": shots}
        )
        check(len(rows) <= 100, "分镜插件每批最多处理 100 个影片工程")
    check(rows, "分镜插件需要至少一个影片工程")
    return rows


def _expected(rows, version):
    result = {}
    for row in rows:
        markers = []
        elapsed = 0
        for shot in row["shots"]:
            markers.append([elapsed + 1, shot["id"]])
            elapsed += shot["frames"]
            if version == 2:
                markers.append([elapsed, shot["id"] + ".OUT"])
        result[row["scene"]] = {
            "first": 1,
            "frames": elapsed,
            "fps": 24,
            "markers": markers,
        }
    return result


def _launch(directory, mode):
    # Never resolve the host from the bundle, caller's PATH or a user preference.
    binary = next(
        (
            p
            for p in (
                Path("/Applications/Blender.app/Contents/MacOS/Blender"),
                Path("/usr/bin/blender"),
            )
            if p.is_file()
        ),
        None,
    )
    check(binary, "未找到受支持的本机 Blender")
    script = Path(__file__).with_name("plugin_worker.py").resolve()
    env = {
        "HOME": str(directory),
        "TMPDIR": str(directory),
        "PATH": "/usr/bin:/bin",
        "XDG_CACHE_HOME": str(directory / "cache"),
        **{
            "BLENDER_USER_" + key.upper(): str(directory / key)
            for key in ("scripts", "config", "extensions", "datafiles")
        },
    }
    cmd = [
        str(binary),
        "-b",
        "--factory-startup",
        "--disable-autoexec",
        "--offline-mode",
        "-noaudio",
        "--python-exit-code",
        "3",
    ]
    if mode == "reopen":
        cmd.append(str(directory / "markers.blend"))
    cmd.extend(["--python", str(script), "--", mode])
    try:
        subprocess.run(
            cmd,
            cwd=directory,
            env=env,
            check=True,
            timeout=75,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.SubprocessError as exc:
        raise ValueError(f"Blender {mode} 失败，请核对 5.x 版本和运行环境") from exc
    return json.loads((directory / (mode + ".json")).read_bytes())


def probe(root, spec, files, pin, destination=None):
    package, code = inspect_package(root, spec["dependencies"], pin)
    version = package["contract"]["version"]
    rows = plans(root, spec, files)
    expected = _expected(rows, version)
    with TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve()
        entry = directory / "scripts" / "addons" / ENTRY
        entry.parent.mkdir(parents=True)
        entry.write_bytes(code)
        emit(directory / "plan.json", {"version": version, "plans": rows})
        first = _launch(directory, "activate")
        check(first["scenes"] == expected, "分镜探测失败，标记或帧位不符")
        # Re-open after physically removing the add-on, in a new process.
        shutil.rmtree(entry.parent)
        second = _launch(directory, "reopen")
        check(first == second, "无插件复开结果不一致")
        blend = directory / "markers.blend"
        report = {
            "blender": first["blender"],
            "plugin": package,
            "films": len(rows),
            "skipped_cad": len(spec["projects"]) - len(rows),
            "markers": sum(len(s["markers"]) for s in expected.values()),
            "estimated_shots": sum(s["estimated"] for r in rows for s in r["shots"]),
            "blend_sha256": digest(blend),
            "offline_mode": True,
            "autoexec": False,
            "reopened_without_plugin": True,
            "executed_plugins": True,
            "persistent_activation": False,
            "independent_acceptance": False,
        }
        if destination is not None:
            shutil.copyfile(blend, destination / blend.name)
            check(
                digest(destination / blend.name) == report["blend_sha256"],
                "输出复查失败",
            )
            emit(
                destination / "timeline.json",
                {"plans": rows, "scenes": first["scenes"]},
            )
        return report
