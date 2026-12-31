"""Build a private, pinned Linux rehearsal image, or verify and boot its offline copy.

The receiving side needs only Python 3.10+ and a local Docker daemon.
No path in a project manifest is interpreted as permission to load an image.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCHEMA = "ft-offline-image/1"
IMAGE = "runtime.tar"
INDEX = "image.json"
MODULE = "frametrace.decision_local.reopen"
ARCH = {"arm64": "aarch64", "amd64": "x86_64"}


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def pin(value):
    require(
        isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value),
        "需要独立的 64 位摘要",
    )
    return value


def image_id(value):
    require(isinstance(value, str) and value.startswith("sha256:"), "需要固定镜像 ID")
    pin(value[7:])
    return value


def docker(*args, timeout=180):
    return subprocess.run(
        ["docker", *args],
        stdin=subprocess.DEVNULL,
        check=True,
        stdout=subprocess.PIPE,
        text=True,
        timeout=timeout,
    ).stdout.strip()


def local_daemon():
    # Do not send project code to a remote Docker context.
    require(
        not os.environ.get("DOCKER_CONTEXT"),
        "请使用本地 Docker socket，取消 DOCKER_CONTEXT",
    )
    host = os.environ.get("DOCKER_HOST") or docker(
        "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    )
    require(host.startswith(("unix:///", "npipe://")), "请指定本地 Docker 引擎")
    system = docker("version", "--format", "{{.Server.Os}}/{{.Server.Arch}}")
    require(
        system in {"linux/" + arch for arch in ARCH},
        "仅支持原生 Linux arm64/amd64 引擎",
    )
    return system.split("/")[1]


def inspect(ref, arch):
    details = json.loads(docker("image", "inspect", image_id(ref)))[0]
    require(
        details["Id"] == ref
        and details["Architecture"] == arch
        and details["Os"] == "linux",
        "镜像版本或架构不符",
    )
    require(not details["Config"].get("Volumes"), "镜像不得声明隐式挂载")
    return details


def web_pin(files):
    require(
        isinstance(files, dict)
        and "index.html" in files
        and all(any(name.endswith(ext) for name in files) for ext in (".js", ".css")),
        "前端文件清单缺失",
    )
    for value in files.values():
        pin(value)
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def validate_report(receipt, arch, web):
    require(
        receipt["schema"] == "ft-reopen/1"
        and isinstance(receipt["version"], str)
        and bool(receipt["version"].strip())
        and receipt["synthetic"] is True
        and receipt["independent_acceptance"] is False
        and receipt["runtime"] == "Linux"
        and receipt["machine"] == ARCH[arch]
        and receipt["interfaces"] == ["lo"]
        and receipt["uid"] == 65532,
        "隔离条件与回执不符",
    )
    stages = receipt["stages"]
    require(set(stages) == {"install", "upgrade", "rollback"}, "缺少切换记录")
    first = stages["install"]
    require(
        set(first["raw"]) == {f"projects/demo-{n:02d}.json" for n in range(1, 31)}
        and len({pin(v) for v in first["raw"].values()}) == 30,
        "工程原件集不完整",
    )
    for step, schema in (("install", 1), ("upgrade", 2), ("rollback", 1)):
        item = stages[step]
        pin(item["manifest"])
        files = item.get("web_files")
        require(
            web_pin(files) == web and files["index.html"] == item["web_sha256"],
            "前端文件与构建时不一致",
        )
        require(
            type(item.get("switch_ms")) is int
            and type(item.get("total_ms")) is int
            and 0 <= item["switch_ms"] <= item["total_ms"],
            "无效的阶段耗时",
        )
        require(
            item["config"]
            == {
                "schema": schema,
                "locale": "zh",
                "theme": "dark" if schema == 1 else "light",
            }
            and item["projects"] == item["http_reads"] == 30
            and type(item["project_differences"]) is int
            and item["project_differences"] == 0
            and item["raw"] == first["raw"]
            and item["executed_plugins"] is False,
            "复开项目、工作台或配置差异 " + step,
        )
        expected_changes = (
            ["config.json", *sorted(first["raw"])]
            if step == "install"
            else ["config.json"]
        )
        require(item["changed"] == expected_changes, "变更清单与阶段不符")
    require(
        stages["rollback"]["manifest"]
        == first["manifest"]
        != stages["upgrade"]["manifest"]
        and stages["rollback"]["switch_ms"] <= 300000,
        "回退清单或耗时异常",
    )


def boot(ref, arch, web):
    inspect(ref, arch)
    # No host mounts, network, plugin activation, shell command or trusted user input.
    cid = docker(
        "create",
        "--pull=never",
        "--network=none",
        "--read-only",
        "--user=65532:65532",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--pids-limit=128",
        "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=192m,mode=1777",
        "--entrypoint=python",
        ref,
        "-B",
        "-s",
        "-m",
        MODULE,
        "--exercise",
    )
    require(re.fullmatch("[0-9a-f]{64}", cid), "启动容器失败")
    try:
        data = json.loads(docker("start", "-a", cid, timeout=600))
        meta = json.loads(docker("inspect", cid))[0]
        config = meta["HostConfig"]
        require(
            meta["Image"] == ref
            and meta["State"]["ExitCode"] == 0
            and config["NetworkMode"] == "none"
            and config["ReadonlyRootfs"] is True
            and not config["Binds"]
            and not meta["Mounts"]
            and not config["Privileged"]
            and not config.get("PortBindings"),
            "容器未干净退出或隔离条件不符",
        )
        validate_report(data, arch, web)
        return {
            "container": cid,
            "network": "none",
            "read_only": True,
            "mounts": [],
            "exit": 0,
            "report": data,
        }
    finally:
        docker("rm", "-f", cid)


def verify(source, expected):
    index = source / INDEX
    tar = source / IMAGE
    require(
        not source.is_symlink()
        and not index.is_symlink()
        and index.is_file()
        and index.stat().st_size <= 16384,
        "镜像清单缺失或无效",
    )
    raw = index.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == pin(expected), "清单摘要不符，停止载入")
    meta = json.loads(raw)
    require(
        meta["schema"] == SCHEMA and meta["arch"] in ARCH and meta["file"] == IMAGE,
        "未知镜像清单",
    )
    image_id(meta["id"])
    image_id(meta["base"])
    for k in ("archive_sha256", "lock_sha256", "web_tree_sha256"):
        pin(meta[k])
    require(
        tar.is_file()
        and not tar.is_symlink()
        and tar.stat().st_size == meta["bytes"] > 0
        and digest(tar) == meta["archive_sha256"],
        "缺少 runtime.tar 或镜像内容有变，停止载入",
    )
    return meta


def restore(source, expected, allow_cached=False):
    meta = verify(source, expected)
    arch = local_daemon()
    require(arch == meta["arch"], "镜像与本地架构不匹配")
    ids = docker("image", "ls", "--no-trunc", "--all", "--quiet").splitlines()
    require(
        allow_cached or not ids,
        "冷启动要求空白镜像库，复验已有镜像请显式加 --allow-cached",
    )
    # Feed the very same checked file descriptor to the loader. No shell or tag lookup.
    with (source / IMAGE).open("rb") as stream:
        snapshot = os.fstat(stream.fileno())
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
        require(h.hexdigest() == meta["archive_sha256"], "传输文件变化")
        stream.seek(0)
        subprocess.run(
            ["docker", "image", "load", "-q"],
            stdin=stream,
            stdout=subprocess.PIPE,
            timeout=900,
            check=True,
        )
        require(
            snapshot.st_mtime_ns == os.fstat(stream.fileno()).st_mtime_ns,
            "载入期间文件变化",
        )
    result = boot(meta["id"], arch, meta["web_tree_sha256"])
    return {
        "manifest": expected,
        "image": meta["id"],
        "prior_images": len(set(ids)),
        "cold": not ids,
        "independent_acceptance": False,
        **result,
    }


def stage(project, target, arch, offline):
    """Assemble only runtime files and hashed wheels. Never copy workspace or local configuration."""
    target.mkdir()
    req = target.parent / "requirements.txt"
    uv = ["uv", "--no-config", *(["--offline"] if offline else [])]
    with req.open("xb") as out:
        subprocess.run(
            [*uv, "export", "--frozen", "--no-dev", "--no-emit-project", "-q"],
            cwd=project,
            stdout=out,
            check=True,
            timeout=90,
        )
    subprocess.run(
        [
            *uv,
            "pip",
            "install",
            "--target",
            str(target / "lib"),
            "--only-binary",
            ":all:",
            "--no-deps",
            "--require-hashes",
            "--python-version",
            "3.12",
            "--python-platform",
            ARCH[arch] + "-manylinux_2_28",
            "--link-mode",
            "copy",
            "--index-url",
            "https://pypi.org/simple",
            "-r",
            str(req),
        ],
        cwd=project,
        check=True,
        timeout=900,
    )
    shutil.rmtree(target / "lib/bin", ignore_errors=True)
    web = project / "client/release"
    files = [
        *(project / "frametrace").rglob("*.py"),
        *(f for f in web.rglob("*") if f.is_file()),
        project / "frametrace/advisor/roadmap.json",
        project / "docs/paired86.json",
        project / "THIRD_PARTY.txt",
        project / "uv.lock",
    ]
    for f in files:
        name = f.relative_to(project)
        require(
            f.is_file()
            and f.resolve() == f
            and all(not part.startswith(".") for part in name.parts),
            "拒绝缺失、隐藏或链接文件",
        )
        dst = target / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
    for entry in [target, *target.rglob("*")]:
        require(not entry.is_symlink(), "拒绝链接")
        entry.chmod(0o755 if entry.is_dir() else 0o644)
    return web_pin(
        {
            f.relative_to(web).as_posix(): digest(f)
            for f in web.rglob("*")
            if f.is_file()
        }
    )


def build(project, dest, base, offline):
    require(
        not dest.exists() and not dest.is_symlink() and dest.parent.is_dir(),
        "请选择全新输出目录",
    )
    arch = local_daemon()
    inspect(base, arch)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp)
        target = folder / "ft"
        web = stage(project, target, arch, offline)
        cid = docker(
            "create",
            "--network=none",
            "--pull=never",
            "--user=65532:65532",
            "--env=PYTHONPATH=/opt/ft/lib:/opt/ft",
            "--env=HOME=/tmp",
            "--env=FT_DEMO_BUILDS=manual",
            "--entrypoint=python",
            base,
            "-B",
            "-s",
            "-m",
            MODULE,
            "--exercise",
        )
        require(re.fullmatch("[0-9a-f]{64}", cid), "创建镜像层失败")
        try:
            docker("cp", str(target), cid + ":/opt/", timeout=900)
            ref = image_id(docker("commit", cid, timeout=900))
        finally:
            docker("rm", "-f", cid)
        result = boot(ref, arch, web)
        out = folder / "bundle"
        out.mkdir(mode=0o700)
        archive = out / IMAGE
        docker("image", "save", "--output", str(archive), ref, timeout=900)
        meta = {
            "schema": SCHEMA,
            "id": ref,
            "base": base,
            "arch": arch,
            "file": IMAGE,
            "bytes": archive.stat().st_size,
            "archive_sha256": digest(archive),
            "lock_sha256": digest(target / "uv.lock"),
            "web_tree_sha256": web,
        }
        index = out / INDEX
        index.write_text(json.dumps(meta, sort_keys=True, indent=2) + "\n")
        expected = digest(index)
        verify(out, expected)
        require(not dest.exists() and not dest.is_symlink(), "输出目录已存在")
        out.rename(dest)
    return {
        "manifest": expected,
        "image": ref,
        "independent_acceptance": False,
        **result,
    }


def compare(source, expected, built, received):
    """Check two local receipts without claiming machine identity or independence."""
    meta = verify(source, expected)
    records = []
    for path in (built, received):
        require(
            path.is_file()
            and not path.is_symlink()
            and path.stat().st_size <= 1_000_000,
            "无效回执",
        )
        entry = json.loads(path.read_bytes())
        require(
            entry["manifest"] == expected
            and entry["image"] == meta["id"]
            and entry["independent_acceptance"] is False
            and entry["read_only"] is True
            and entry["mounts"] == []
            and entry["network"] == "none"
            and type(entry["exit"]) is int
            and entry["exit"] == 0,
            "镜像、环境或回执不一致",
        )
        pin(entry["container"])
        validate_report(entry["report"], meta["arch"], meta["web_tree_sha256"])
        records.append(entry)
    a, b = records
    require(
        a["container"] != b["container"]
        and "prior_images" not in a
        and b["cold"] is True
        and type(b["prior_images"]) is int
        and b["prior_images"] == 0,
        "需要构建及空白镜像库的不同回执",
    )
    require(a["report"]["version"] == b["report"]["version"], "软件版本不一致")
    timings = {}
    for phase in ("install", "upgrade", "rollback"):
        x, y = (e["report"]["stages"][phase] for e in records)
        for key in ("raw", "config", "manifest", "changed", "web_files"):
            require(x[key] == y[key], "跨环境复核不一致 " + phase + " / " + key)
        timings[phase] = [x["switch_ms"], y["switch_ms"]]
    return {
        "image": meta["id"],
        "manifest": expected,
        "projects": 30,
        "reads_per_environment": 90,
        "web_files_per_stage": len(a["report"]["stages"]["install"]["web_files"]),
        "switch_ms": timings,
        "differences": 0,
        "physical_devices_verified": False,
        "independent_acceptance": False,
    }


def main(argv=None):
    p = argparse.ArgumentParser(
        description="镜证 88 · 可信镜像离线复开，仅使用内置测试工程"
    )
    sub = p.add_subparsers(required=True, dest="command")
    b = sub.add_parser("build")
    b.add_argument("--base", required=True)
    b.add_argument("--output", type=Path, required=True)
    b.add_argument("--offline", action="store_true")
    for name in ("verify", "reopen", "compare"):
        q = sub.add_parser(name)
        q.add_argument("--source", type=Path, required=True)
        q.add_argument("--expected", required=True)
        if name == "reopen":
            q.add_argument("--allow-cached", action="store_true")
        if name == "compare":
            q.add_argument("--built", type=Path, required=True)
            q.add_argument("--received", type=Path, required=True)
    args = p.parse_args(argv)
    try:
        if args.command == "build":
            result = build(
                Path(__file__).resolve().parents[1],
                args.output.absolute(),
                image_id(args.base),
                args.offline,
            )
        elif args.command == "verify":
            result = verify(args.source, args.expected)
        elif args.command == "compare":
            result = compare(args.source, args.expected, args.built, args.received)
        else:
            result = restore(args.source, args.expected, args.allow_cached)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (KeyError, ValueError, TypeError, OSError, subprocess.SubprocessError) as e:
        print(
            str(e)
            if type(e) is ValueError
            else "无法完成，请核对镜像、工具版本、运行环境与资源余量",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
