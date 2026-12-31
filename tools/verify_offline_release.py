"""macOS 离线复验，准备一次，在三个新环境分别测试合成 PDF 和双向单镜改稿。

先构建 client/release。使用与 uv.lock 匹配的 CPython 3.12、uv 缓存、
FFmpeg、ffprobe 和本机字体。临时目录与缓存、源码需位于同一 APFS 卷。
.venv/bin/python -B tools/verify_offline_release.py --out offline-report.json
省略 --out 时向标准输出写 JSON。只比较成片摘要，不以跨次相同为通过条件。
"""

from __future__ import annotations

import argparse
import json
import os
import runpy
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
KIT_TOOL = ROOT / "tools/offline_kit.py"
SMOKE = ROOT / "tests/pipeline_registry/offline_smoke.py"
SANDBOX = ["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny network*)"]


def installed_smoke():
    """Invoked by a clean installed interpreter, with no source checkout on sys.path."""
    try:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
    except PermissionError:
        pass
    else:
        raise RuntimeError("Expected blocked loopback bind")
    base = Path.cwd().resolve()
    assert __debug__ and Path(sys.prefix).resolve() == base / ".venv"
    sys.path.insert(0, str(base))
    smoke = runpy.run_path(str(SMOKE))
    from frametrace import package
    from frametrace.projects import Project, validate_change

    assert Path(package.__file__).resolve().is_relative_to(base)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        work = Path(tmp)
        # Existing smoke: parse two PDF pages, edit S02, check S01, source and ZIP.
        second = smoke["run"](work)
        assert second["reused"] == ["S01"] and second["rendered"] == ["S02"]
        assert second["sha256"] == package.digest(work / "b/movie.mp4")
        # Invert the edit so S02 must now be reused from the last revision.
        old = Project.model_validate_json((work / "b/project.json").read_bytes())
        data = old.model_dump()
        shot = data["shots"][0]
        for field in ("text", "title", "narration"):
            shot[field] = shot[field].replace("20", "22")
        new = validate_change(old, Project.model_validate(data))
        assert new.shots[0].quote == "Fixed load 20 kW" and "22" in new.shots[0].text
        assert new.shots[1] == old.shots[1]
        first = package.compile_project(
            new, work / "c", work / "cache", work / "assets"
        )
        assert first["reused"] == ["S02"] and first["rendered"] == ["S01"]
        assert first["sha256"] == package.digest(work / "c/movie.mp4")
        for name in ("S01", "S02"):
            before, after = (
                package.digest(work / revision / "shots" / f"{name}.mp4")
                for revision in ("b", "c")
            )
            assert (before == after) == (name == "S02")
        print(
            json.dumps(
                {
                    "loopback_bind_denied": True,
                    "pdf_pages": 2,
                    "edit_second": second,
                    "edit_first": {k: first[k] for k in second},
                }
            )
        )


def verify(report, temp):
    env = {
        key: os.environ[key]
        for key in ("PATH", "HOME", "UV_CACHE_DIR", "LANG", "LC_ALL", "FRAMETRACE_FONT")
        if key in os.environ
    }
    env["TMPDIR"] = str(temp)
    kit = temp / "kit"

    def launch(step, *command, cwd=temp):
        report["stage"] = step
        result = subprocess.run(
            [*SANDBOX, *command],
            cwd=cwd,
            env=env,
            capture_output=True,
            timeout=300,
            check=True,
        )
        return json.loads(result.stdout)

    tool = [sys.executable, "-I", "-B", KIT_TOOL]
    prepared = launch("prepare", *tool, "prepare", "--kit", kit, "--clone")
    report["kit"] = prepared
    check = ["--kit", kit, "--sha256", prepared["manifest_sha256"]]
    if launch("verify", *tool, "verify", *check) != prepared:
        raise ValueError("Manifest verification mismatch")
    report["manifest_verified"] = True
    for number in range(1, 4):
        start = monotonic()
        with tempfile.TemporaryDirectory(dir=temp) as scratch:
            target = Path(scratch) / "install"
            installed = launch(
                f"install-{number}",
                *tool,
                "install",
                *check,
                "--clone",
                "--target",
                target,
            )
            if installed != prepared:
                raise ValueError("Installation mismatch")
            evidence = launch(
                f"smoke-{number}",
                target / ".venv/bin/python",
                "-I",
                "-B",
                "-c",
                "import runpy,sys; runpy.run_path(sys.argv[1])['installed_smoke']()",
                Path(__file__).resolve(),
                cwd=target,
            )
            report["runs"].append(
                {
                    "number": number,
                    "install_verified": True,
                    **evidence,
                    "elapsed_seconds": round(monotonic() - start, 3),
                }
            )
    report["movie_hashes_match"] = {
        key: len({run[key]["sha256"] for run in report["runs"]}) == 1
        for key in ("edit_second", "edit_first")
    }


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--out", type=Path, help="写入新建的 JSON 文件，拒绝覆盖")
    parser.add_argument("--temp-parent", type=Path, help="同卷临时目录的父目录")
    args = parser.parse_args()
    if args.out and (
        args.out.exists() or args.out.is_symlink() or not args.out.parent.is_dir()
    ):
        parser.error("报告须写到现有目录中的新文件")
    report = {
        "schema": "frametrace.offline-release.v1",
        "sandbox": "macOS deny network*",
        "synthetic": True,
        "independent_devices": False,
        "stage": "preflight",
        "passed": False,
        "runs": [],
    }
    try:
        if sys.platform != "darwin" or sys.version_info[:2] != (3, 12):
            raise RuntimeError("macOS + CPython 3.12 required")
        with tempfile.TemporaryDirectory(
            prefix="frametrace-kit-", dir=args.temp_parent
        ) as tmp:
            verify(report, Path(tmp).resolve())
            report["stage"] = "cleanup"
        report.update(stage="complete", passed=True)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        # Never expose captured process output, absolute paths or the environment.
        report["error"] = type(exc).__name__
        if isinstance(exc, subprocess.CalledProcessError):
            report["exit_code"] = exc.returncode
    payload = json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        with args.out.open("x", encoding="utf-8") as out:
            out.write(payload)
    else:
        print(payload, end="")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
