"""Launcher and derivative checks. All timing fixtures are synthetic."""

import zipfile

import pytest

from tools import study_steps as steps
from tools.handoff_study import decode, digest, encode, verify

from . import test_handoff_study as handoff

original_files = handoff.original_files
textured = handoff.textured
case = handoff.case


@pytest.fixture
def inputs(tmp_path, case):
    plan, run = case
    (tmp_path / "plan.json").write_bytes(encode(plan))
    return run


def test_launchers_are_pinned(tmp_path, inputs):
    steps.take("prepare", tmp_path, inputs["plan"])
    assert len(list(tmp_path.glob("*.command"))) == 3
    for path in tmp_path.glob("*.command"):
        code = path.read_text()
        assert inputs["plan"] in code and "tools.study_steps" in code
    with pytest.raises(FileExistsError):
        steps.take("prepare", tmp_path, inputs["plan"])
    with pytest.raises(ValueError):
        steps.take("open", tmp_path, "b" * 64)
    (tmp_path / "replacement.png").write_bytes(b"changed")
    with pytest.raises(ValueError):
        steps.take("derive", tmp_path, inputs["plan"])


def test_lesson_zip_requires_written_lines(tmp_path, inputs, monkeypatch):
    target = tmp_path / "lesson.zip"
    with zipfile.ZipFile(target) as z:
        native = z.read("studio.blend")
    target.unlink()
    path = tmp_path / "texture-copy" / "studio.blend"
    path.write_bytes(native)
    for lines in (["", "x"], ["FT-002", ""], ["FT-001", "y"], ["FT-002", "a\nb"]):
        with pytest.raises(ValueError):
            steps.pack(tmp_path, "FT-002", lines)
    answers = iter(("FT-002 演练", "演练第二句"))
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    steps.take("lesson", tmp_path, inputs["plan"])
    inputs["lesson"] = digest(target.read_bytes())
    report = verify((tmp_path / "plan.json").read_bytes(), encode(inputs), tmp_path)
    assert not report["human_verified"] and not report["independent_acceptance"]
    with pytest.raises(FileExistsError):
        steps.pack(tmp_path, "FT-002", ["FT-002", "复查"])
    path.write_bytes(b"unexpected")
    with pytest.raises(ValueError):
        steps.pack(tmp_path, "FT-002", ["FT-002", "复查"])


def test_open_step_binds_clock_and_worksheet(tmp_path, inputs, monkeypatch):
    # The fixture has a static receipt already. Simulate only the receiving CLI here.
    monkeypatch.setattr(steps.receiver, "main", lambda argv: 0)
    steps.take("open", tmp_path, inputs["plan"])
    proof = decode((tmp_path / "reopen" / "receipt.json").read_bytes())["observation"]
    assert (
        proof["started_ms"] <= proof["finished_ms"] and proof["plan"] == inputs["plan"]
    )
    assert (tmp_path / "reopen" / "studio.blend").is_file()


def test_public_launchers_resolve_only_an_external_install(tmp_path):
    import os
    import shutil
    import subprocess

    zsh = shutil.which("zsh")
    if not zsh:
        pytest.skip("macOS participant launchers require zsh")
    study = tmp_path / "practice"
    study.mkdir()
    steps.launchers(study, "a" * 64)
    entry = study / "01-复开.command"
    install = tmp_path / "Developer" / "FrameTrace-Studio"
    for base in (install, study / "misplaced"):
        interpreter = base / ".venv/bin/python"
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text('#!/bin/sh\nprintf "%s" "$PWD"\n')
        interpreter.chmod(0o700)
        (base / "tools").mkdir()
        (base / "tools/study_steps.py").touch()

    def start(**overrides):
        return subprocess.run(
            [zsh, "-f", str(entry)], cwd=study, text=True, capture_output=True,
            env={"HOME": str(tmp_path), "PATH": os.defpath, **overrides},
        )

    expected = str(install.resolve())
    assert start().stdout == expected
    assert start(FT_INSTALL=expected).stdout == expected
    assert start(FT_INSTALL="misplaced").returncode == 1
    assert start(FT_INSTALL=str(study / "misplaced")).returncode == 1
