"""Explicit opt-in integration test with local Blender. Never use a user project."""

import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from frametrace.decision_local import plugin_runtime
from frametrace.decision_local.files import digest, emit
from frametrace.decision_local.migration import install
from frametrace.decision_local.plugin_package import PINS
from frametrace.projects import sample


def exercise(directory):
    directory.mkdir(mode=0o700)
    target = directory / "installed"
    log = []

    def command(label, *args):
        started = time.monotonic()
        proc = subprocess.run(
            [sys.executable, "-m", "frametrace.decision_local", *map(str, args)],
            check=True,
            stdout=subprocess.PIPE,
            timeout=180,
        )
        report = json.loads(proc.stdout)
        emit(directory / (label + ".json"), report)
        log.append({"step": label, "seconds": round(time.monotonic() - started, 3)})
        print(log[-1], flush=True)
        return report

    def snapshot(root):
        return {
            str(p.relative_to(root)): digest(p) for p in root.rglob("*") if p.is_file()
        }

    def build(version):
        source = directory / f"source{version}"
        bundle = directory / f"release{version}"
        (source / "projects").mkdir(parents=True)
        emit(
            source / "config.json",
            {
                "theme": "dark" if version == 1 else "light",
                "schema": version,
                "locale": "zh",
            },
        )
        ids = [f"case-{i:02}" for i in range(30)]
        for i, name in enumerate(ids):
            project = sample("heat")
            project.title = name
            project.shots[0].window = 72 + i
            project.shots[2].lead = i
            (source / "projects" / (name + ".json")).write_text(
                project.model_dump_json(), "utf-8"
            )
        package = command(
            f"pack{version}",
            "plugin-pack",
            "--version",
            version,
            "--output",
            source / "plugins",
        )
        assert package["dependency"]["sha256"] == PINS[version]
        spec = directory / f"spec{version}.json"
        emit(spec, {"projects": ids, "dependencies": [package["dependency"]]})
        result = command(
            f"export{version}",
            "export",
            "--source",
            source,
            "--input",
            spec,
            "--output",
            bundle,
        )
        return bundle, result["manifest"]

    def apply(operation, label, version, bundle, expected, previous=None):
        options = [
            "--source",
            bundle,
            "--output",
            target,
            "--host",
            version,
            "--plugin-pin",
            PINS[version],
        ]
        plan = command(label + "-preview", "preview", *options)
        assert (
            not plan["applied"] and not plan["executed_plugins"] and not plan["issues"]
        )
        assert plan["previous"] == previous and plan["manifest"] == expected
        if previous:
            options += ["--previous", previous]
        result = command(label, operation, *options, "--expected", expected)
        assert result["probe"]["markers"] == version * 120
        assert result["probe"]["reopened_without_plugin"]
        assert result["executed_plugins"] and not result["independent_acceptance"]
        assert snapshot(target) == snapshot(bundle)
        return result

    def render(label, version, expected):
        out = directory / label
        result = command(
            label,
            "plugin-run",
            "--source",
            target,
            "--host",
            version,
            "--expected",
            expected,
            "--plugin-pin",
            PINS[version],
            "--output",
            out,
        )
        assert digest(out / "markers.blend") == result["blend_sha256"]
        timeline = json.loads((out / "timeline.json").read_bytes())
        assert len(timeline["scenes"]) == 30
        for i, plan in enumerate(timeline["plans"]):
            markers = timeline["scenes"][plan["scene"]]["markers"]
            assert [73 + i, "S02"] in markers
            assert ([72 + i, "S01.OUT"] in markers) == (version == 2)
        return timeline

    a, ha = build(1)
    b, hb = build(2)
    assert snapshot(a / "projects") == snapshot(b / "projects")
    apply("restore", "install", 1, a, ha)
    original = render("original", 1, ha)

    # Simulate loss of the new private .blend after a real activation, before
    # the second Blender process attempts to read it. No user files involved.
    launch = plugin_runtime._launch

    def misplaced(path, mode):
        assert digest(target / "manifest.json") == hb
        if mode == "reopen":
            (path / "markers.blend").rename(path / "missing.blend")
        return launch(path, mode)

    with patch.object(plugin_runtime, "_launch", misplaced):
        try:
            install(
                b, target, 2, apply=True, expected=hb, previous=ha, plugin_pin=PINS[2]
            )
        except ValueError as exc:
            assert "reopen" in str(exc)
            assert snapshot(target) == snapshot(a)
            log.append({"step": "missing-blend", "error": str(exc), "restored": ha})
        else:
            raise AssertionError("missing .blend passed")
    assert original == render("recovered", 1, ha)
    upgrade = apply("restore", "upgrade", 2, b, hb, ha)
    render("updated", 2, hb)
    apply("rollback", "rollback", 1, Path(upgrade["backup"]), ha, hb)
    assert original == render("rolled-back", 1, ha)
    assert snapshot(target / "projects") == snapshot(directory / "source1/projects")
    emit(
        directory / "summary.json",
        {
            "steps": log,
            "projects": 30,
            "project_hash_changes": 0,
            "timeline_changes_after_rollback": 0,
            "lost_blend_recovered": True,
            "independent_acceptance": False,
        },
    )


if __name__ == "__main__":
    exercise(Path(sys.argv[1]).resolve())
