"""Local, staged ACE Music v1 Flash. No launcher, service or downloader fallback."""

import hashlib
import json
import os
import platform
import shutil
import signal
import subprocess
import tempfile
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..advisor.datafilm import check, integer, text
from ..power_review.common import fields
from .weights import REVISION, WEIGHTS

SANDBOX = "/usr/bin/sandbox-exec"
TIMEOUT = 1200


def validate(data):
    fields(data, "prompt seconds bpm seed confirm")
    check(data["confirm"] is True, "请明确确认本次本地配乐生成")
    text(data["prompt"], 800)
    integer(data["seconds"], 10, 180)
    integer(data["bpm"], 40, 200)
    integer(data["seed"], 0, 2147483647)
    return data


@dataclass(frozen=True)
class Install:
    root: Path
    version: str
    stamp: tuple

    @property
    def python(self):
        return self.root / "runtime/bin/python"


def _stamp(path):
    s = path.stat()
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _directory():
    setting = os.environ.get("FT_ACE_HOME")
    config = Path.home() / ".config/frametrace/ace-home"
    if setting is None and config.is_file():
        setting = config.read_text(encoding="utf8").strip()
    check(
        setting and Path(setting).is_absolute(),
        "请先在本机配置 FT_ACE_HOME，指向 ACE Music 部署目录",
    )
    return Path(setting).resolve()


def installation():
    """Fast metadata check only. Full verification precedes actual generation."""
    try:
        root = _directory()
        check(root.is_dir(), "ACE Music 目录不可用，请接回模型盘并刷新")
        check(
            platform.system() == "Darwin"
            and platform.machine() == "arm64"
            and os.access(SANDBOX, os.X_OK),
            "此执行端需要 Apple 芯片 Mac 和本机网络隔离工具",
        )
        check(shutil.which("ffmpeg"), "配乐核验需要本机 FFmpeg")
        py = root / "runtime/bin/python"
        check(
            py.is_file()
            and os.access(py, os.X_OK)
            and (root / "source/acemusic/generate.py").is_file(),
            "未找到 ACE Music Python 环境或生成模块",
        )
        check(
            any(
                all((p / n).is_dir() for n in ("mlx", "mlx_lm", "mlx_dspark"))
                for p in (root / "runtime/lib").glob("python*/site-packages")
            ),
            "缺少 MLX 推理依赖",
        )
        version = tomllib.loads((root / "source/pyproject.toml").read_text())[
            "project"
        ]["version"]
        text(version, 48)
        models = root / "models"
        label = json.loads((models / "config.json").read_text())
        lm = json.loads((models / "lm/config.json").read_text())
        check(
            label["model"] == "ace-music-v1-flash"
            and label["components"]["lm"]["precision"] == "bf16"
            and lm["dtype"] == "bfloat16"
            and not lm.get("quantization")
            and not lm.get("quantization_config"),
            "需原版 Flash BF16 权重，禁止切换到量化模型",
        )
        names = (
            "lm/tokenizer.json",
            "lm/loop/config.json",
            "drafter/config.json",
            "dit/config.json",
            "dit/tokenizer/tokenizer.json",
            "decoder/config.json",
        )
        check(
            all((models / name).is_file() for name in names), "模型配置或分词器不完整"
        )
        actual = {
            p.relative_to(models).as_posix()
            for part in ("lm", "lm/loop", "drafter", "dit", "decoder")
            for p in (models / part).glob("*.safetensors")
        }
        check(actual == set(WEIGHTS), "权重目录含有缺失或未登记的检查点")
        stamp = tuple(_stamp(models / name) for name in WEIGHTS)
        check(
            all(
                s[2] == size
                for s, (size, _) in zip(stamp, WEIGHTS.values(), strict=True)
            ),
            "权重大小不符，请核对 BF16 版本",
        )
        check(
            (root / "tmp").is_dir()
            and os.access(root / "tmp", os.W_OK)
            and shutil.disk_usage(root / "tmp").free >= 512 * 1024**2,
            "ACE 临时目录不可写或空间不足 512 MiB",
        )
        return Install(root, version, stamp)
    except (
        OSError,
        KeyError,
        TypeError,
        UnicodeError,
        tomllib.TOMLDecodeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("ACE Music 部署不完整，请检查模型盘与配置") from exc


@lru_cache(maxsize=2)
def verified(install):
    for name, (_, expected) in WEIGHTS.items():
        with (install.root / "models" / name).open("rb") as stream:
            check(
                hashlib.file_digest(stream, "sha256").hexdigest() == expected,
                "BF16 权重校验不一致，未启动推理",
            )
    check(installation() == install, "模型盘已改变，需重新验证")
    return REVISION


def command(install, job, target):
    # Explicitly select the full LM. The upstream MLX default can be four bits.
    return [
        SANDBOX,
        "-p",
        "(version 1)(allow default)(deny network*)",
        str(install.python),
        "-B",
        "-m",
        "acemusic.generate",
        "--models",
        str(install.root / "models"),
        "--target",
        str(install.root / "models/lm"),
        "--backend",
        "mlx",
        "--lm-backend",
        "mlx",
        "--bits",
        "16",
        "--staged",
        "--ar-python",
        str(target.parent / "worker"),
        "--audio-python",
        str(target.parent / "worker"),
        "--out",
        str(target),
        "--duration",
        str(job["seconds"]),
        "--seed",
        str(job["seed"]),
        "--caption",
        f"Original instrumental underscore, no vocals, {job['bpm']} BPM. {job['prompt']}",
        "--lyrics",
        "",
        "--quiet",
    ]


def _run(install, job, folder):
    launcher = folder / "worker"
    launcher.write_text(
        '#!/bin/sh\nexec "$ACEMUSIC_PYTHON" -B "$FT_MLX_BOOTSTRAP" "$@"\n',
        encoding="utf8",
    )
    launcher.chmod(0o700)
    env = {
        "ACEMUSIC_PYTHON": str(install.python),
        "FT_MLX_BOOTSTRAP": str(Path(__file__).with_name("worker.py").resolve()),
        "PATH": f"{install.python.parent}:/usr/bin:/bin:/opt/homebrew/bin",
        "HOME": str(folder),
        "TMPDIR": str(folder),
        "XDG_CACHE_HOME": str(folder),
        "LANG": "en_US.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "HF_HUB_OFFLINE": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "TOKENIZERS_PARALLELISM": "false",
        "ACEMUSIC_WEIGHT_BITS": "16",
    }
    with subprocess.Popen(
        command(install, job, folder / "out"),
        cwd=install.root / "source",
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        umask=0o077,
    ) as process:
        try:
            out, errors = process.communicate(timeout=TIMEOUT)
        except subprocess.TimeoutExpired as exc:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise ValueError("本机配乐超时，已停止本次生成") from exc
        if process.returncode and errors and b"GPU Timeout" in errors:
            raise ValueError("Metal 载入超时，请检查模型盘速度和统一内存，保留原声")
        check(
            process.returncode == 0,
            "ACE Music 推理未完成，请核对本地运行环境与可用内存",
        )
    receipt = json.loads(out.splitlines()[-1])
    session = Path(receipt["session"])
    check(
        session.parent == folder / "out" and session.resolve() == session,
        "配乐回执目录异常",
    )
    music = session / "music.wav"
    check(
        music.is_file()
        and not music.is_symlink()
        and music.stat().st_size <= 54_000_000,
        "配乐回片异常",
    )
    samples = receipt["samples"]
    check(type(samples) is int and samples > 0, "回片样点计数异常")
    check(
        samples == job["seconds"] * 48000,
        f"回片为 {samples / 48000:.3f} 秒，与目标不一致，请换种子或调整片段时长",
    )
    return music.read_bytes()


def render(job, install, before_launch=None):
    validate(job)
    try:
        verified(install)
        # Full verification on a removable drive can take several minutes.
        # A project or permission change during that wait must cancel launch.
        if before_launch is not None:
            before_launch()
        with tempfile.TemporaryDirectory(
            prefix="frametrace-", dir=install.root / "tmp"
        ) as tmp:
            audio = _run(install, job, Path(tmp))
        check(installation() == install, "生成期间模型文件已改变，已隔离回片")
        return audio
    except (
        OSError,
        KeyError,
        IndexError,
        TypeError,
        UnicodeError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("模型盘不可用或返回的配乐回执异常") from exc
