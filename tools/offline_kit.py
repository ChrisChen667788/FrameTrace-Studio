"""Prepare, validate and install FrameTrace runtime dependencies without downloads.

Run prepare with the locked project interpreter. Copy the kit and the project
separately. Installation uses only CPython's standard library and a trusted,
out-of-band manifest digest. Never copies workspaces, wheel cache metadata,
development dependencies, interpreter binaries, fonts, credentials or models.
"""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import importlib.metadata
import json
import os
import shutil
import sys
import sysconfig
import tomllib
import venv
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def target():
    return [sys.implementation.cache_tag, sysconfig.get_platform(), sys.platform]


def locked(lock):
    entries = tomllib.loads(lock.read_text("utf-8"))["package"]
    items = {x["name"]: x for x in entries}
    require(
        len(items) == len(entries) and "frametrace" in items,
        "Ambiguous or missing locked runtime",
    )
    queue = ["frametrace"]
    keep = {}
    while queue:
        name = queue.pop()
        if name in keep:
            continue
        pkg = items[name]
        keep[name] = pkg
        for dep in pkg.get("dependencies", []):
            require(
                dep.get("marker")
                in (
                    None,
                    "platform_python_implementation != 'PyPy'",
                    "implementation_name != 'PyPy'",
                ),
                "Unsupported runtime marker",
            )
            queue.append(dep["name"])
    keep.pop("frametrace")
    return keep


def safe(path):
    p = PurePosixPath(path)
    require(
        not p.is_absolute()
        and p.parts
        and ".." not in p.parts
        and "\\" not in path
        and ":" not in path
        and str(p) == path,
        "Unsafe package member",
    )
    return Path(path)


def cached(pkg, cache):
    name = pkg["name"]
    version = pkg["version"]
    dist = importlib.metadata.distribution(name)
    require(dist.version == version, "Installed version differs from lock: " + name)
    tags = [
        v[5:] for v in dist.read_text("WHEEL").splitlines() if v.startswith("Tag: ")
    ]
    root = cache / "wheels-v6" / "pypi" / name
    choices = [
        p
        for p in root.glob(version + "-*")
        if p.is_dir() and any(t in p.name for t in tags)
    ]
    require(len(choices) == 1, "Expected a unique cached wheel for " + name)
    wheel = choices[0]
    metadata = (root / (wheel.name + ".http")).read_bytes()
    # The cache does not keep the original wheel. Match the recorded digest and
    # filename to uv.lock, then independently verify every unpacked RECORD entry.
    matches = [
        x
        for x in pkg["wheels"]
        if x["hash"].removeprefix("sha256:").encode() in metadata
        and x["url"].split("/")[-1].encode() in metadata
    ]
    require(len(matches) == 1, "Cached wheel differs from lock: " + name)
    return wheel.resolve(), matches[0]["hash"]


def recorded_files(folder):
    entries = list(folder.glob("*.dist-info/RECORD"))
    require(len(entries) == 1, "Expected a single distribution RECORD")
    record = entries[0]
    with record.open(encoding="utf-8", newline="") as file:
        for member, reference, size in csv.reader(file):
            path = folder / safe(member)
            require(
                path.is_file() and not path.is_symlink() and path.resolve() == path,
                "Missing or linked wheel file",
            )
            sha = digest(path)
            if path != record:
                expected = "sha256=" + base64.urlsafe_b64encode(
                    bytes.fromhex(sha)
                ).decode().rstrip("=")
                require(
                    reference == expected and int(size) == path.stat().st_size,
                    "Corrupt cache member " + member,
                )
            require(
                ".data/" not in member and not member.endswith(".pth"),
                "Wheel requires unsupported installation hooks",
            )
            yield member, path, sha


def resources(project, cache):
    lock = project / "uv.lock"
    manifest = {
        "schema": 1,
        "target": target(),
        "lock": digest(lock),
        "wheels": {},
        "files": {},
        "bytes": 0,
    }
    files = {}

    def add(name, path, sha):
        require(name not in files, "Overlapping wheel or UI member " + name)
        manifest["files"][name] = sha
        manifest["bytes"] += path.stat().st_size
        files[name] = path

    for name, pkg in sorted(locked(lock).items()):
        folder, reference = cached(pkg, cache)
        manifest["wheels"][name] = reference
        for member, path, sha in recorded_files(folder):
            add("python/" + member, path, sha)
    ui = project / "client/release"
    require(
        (ui / "index.html").is_file() and not ui.is_symlink(),
        "Missing built client/release",
    )
    for path in sorted(ui.rglob("*")):
        require(not path.is_symlink(), "Linked UI member")
        if path.is_file():
            relative = path.relative_to(ui).as_posix()
            require(
                not any(part.startswith(".") for part in safe(relative).parts),
                "Hidden UI member",
            )
            add("web/" + relative, path, digest(path))
    # Only runtime source and known constant data are installable. Never walk workspace/.
    for file in sorted((project / "frametrace").rglob("*.py")):
        require(not file.is_symlink() and file.is_file(), "Linked source member")
        add("app/" + file.relative_to(project).as_posix(), file, digest(file))
    for item in (
        "frametrace/advisor/roadmap.json",
        "docs/paired86.json",
        "THIRD_PARTY.txt",
        "uv.lock",
    ):
        file = project / item
        require(
            not file.is_symlink() and file.is_file(), "Missing runtime file: " + item
        )
        add("app/" + item, file, digest(file))
    return manifest, files


def transfer(source, dest, sha, clone=False):
    dest.parent.mkdir(parents=True, exist_ok=True)
    if clone and sys.platform == "darwin" and source.stat().st_size >= 128 * 1024:
        import ctypes

        status = ctypes.CDLL(None).clonefile(os.fsencode(source), os.fsencode(dest), 0)
        require(status == 0, "Cannot create a same-volume clone")
    else:
        require(not clone or sys.platform == "darwin", "Clone mode requires macOS")
        shutil.copyfile(source, dest)
    require(digest(dest) == sha, "Transfer failed integrity check")


def summary(data, checksum):
    return {
        "manifest_sha256": checksum,
        "runtime_packages": len(data["wheels"]),
        "files": len(data["files"]),
        "bytes": data["bytes"],
        "target": data["target"],
    }


def prepare(project, cache, dest=None, *, clone=False):
    data, files = resources(project, cache)
    raw = json.dumps(
        data, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    if dest is not None:
        dest.mkdir(mode=0o700)
        try:
            for key, path in sorted(
                files.items(), key=lambda x: x[0].startswith("python/")
            ):
                transfer(path, dest / key, data["files"][key], clone)
            (dest / "manifest.json").write_bytes(raw)
        except BaseException:
            shutil.rmtree(dest)
            raise
    return summary(data, hashlib.sha256(raw).hexdigest())


def verify(project, kit, checksum):
    require(not kit.is_symlink(), "Linked kit refused")
    root = kit.resolve()
    manifest = root / "manifest.json"
    require(
        not manifest.is_symlink() and manifest.stat().st_size <= 8000000,
        "Invalid manifest",
    )
    raw = manifest.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == checksum, "Manifest digest mismatch")
    data = json.loads(raw)
    lock = project / "uv.lock"
    require(
        data["schema"] == 1
        and data["target"] == target()
        and data["lock"] == digest(lock),
        "Wrong platform, interpreter or lock",
    )
    pkgs = locked(lock)
    require(set(pkgs) == set(data["wheels"]), "Dependency list differs")
    for key, ref in data["wheels"].items():
        require(ref in {item["hash"] for item in pkgs[key]["wheels"]}, "Unlisted wheel")
    present = set()
    for p in root.rglob("*"):
        require(not p.is_symlink(), "Linked package member")
        if p.is_file() and p != manifest:
            # macOS writes separate AppleDouble metadata to exFAT. It is not
            # application content. Never install it or accept arbitrary extras.
            if (
                p.name.startswith("._")
                and len(p.name) > 2
                and p.with_name(p.name[2:]).exists()
            ):
                with p.open("rb") as sidecar:
                    if sidecar.read(4) == bytes.fromhex("00051607"):
                        continue
            present.add(p.relative_to(root).as_posix())
    # Report every difference before creating a target environment. A missing
    # file must not mask an unrelated changed binary or unexpected extra file.
    expected = set(data["files"]) | {"web/index.html"}
    require("web/index.html" in data["files"], "Missing UI entry in manifest")
    issues = ["missing " + name for name in sorted(expected - present)]
    issues += ["extra " + name for name in sorted(present - expected)]
    for name, sha in data["files"].items():
        relative = safe(name)
        require(relative.parts[0] in ("web", "python", "app"), "Unknown package root")
        if name in present and digest(root / relative) != sha:
            issues.append("changed " + name)
    if issues:
        raise ValueError(
            "Package integrity check failed: " + json.dumps(issues, ensure_ascii=False)
        )
    return data


def install(project, kit, checksum, target_dir, *, clone=False, copies=False):
    data = verify(project, kit, checksum)
    # Use a dedicated new destination. Do not copy over existing virtualenvs.
    target_dir.mkdir(mode=0o700)
    try:
        env = target_dir / ".venv"
        venv.EnvBuilder(with_pip=False, symlinks=not copies and os.name != "nt").create(
            env
        )
        site = Path(
            sysconfig.get_path(
                "purelib",
                scheme="venv",
                vars={"base": str(env.resolve()), "platbase": str(env.resolve())},
            )
        )
        require(site.is_relative_to(env.resolve()), "Invalid environment path")
        for key, sha in data["files"].items():
            zone, *rest = safe(key).parts
            dest = (
                {
                    "python": site,
                    "web": target_dir / "client/release",
                    "app": target_dir,
                }[zone]
            ).joinpath(*rest)
            require(not dest.exists(), "Unexpected destination member")
            transfer(kit / key, dest, sha, clone)
    except BaseException:
        shutil.rmtree(target_dir)
        raise
    return summary(data, checksum)


def main():
    parser = argparse.ArgumentParser(description="FrameTrace offline runtime installer")
    parser.add_argument("action", choices=["audit", "prepare", "verify", "install"])
    parser.add_argument("--kit", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--sha256", help="Trusted digest printed by prepare")
    parser.add_argument(
        "--cache",
        type=Path,
        default=Path(os.environ.get("UV_CACHE_DIR", Path.home() / ".cache/uv")),
    )
    parser.add_argument(
        "--clone",
        action="store_true",
        help="Use same-volume APFS clones for large files",
    )
    parser.add_argument(
        "--copies",
        action="store_true",
        help="Copy local interpreter on filesystems without symlinks",
    )
    args = parser.parse_args()
    try:
        require(
            sys.version_info[:2] == (3, 12) and sys.implementation.name == "cpython",
            "CPython 3.12 is required",
        )
        require(args.action == "audit" or args.kit, "Specify --kit")
        if args.action in ("audit", "prepare"):
            result = prepare(
                ROOT,
                args.cache,
                args.kit if args.action == "prepare" else None,
                clone=args.clone,
            )
        else:
            require(args.sha256, "Supply the trusted --sha256 separately")
            if args.action == "verify":
                result = summary(verify(ROOT, args.kit, args.sha256), args.sha256)
            else:
                require(args.target, "Specify a new --target directory")
                result = install(
                    ROOT,
                    args.kit,
                    args.sha256,
                    args.target,
                    clone=args.clone,
                    copies=args.copies,
                )
        print(json.dumps(result, sort_keys=True))
    except (
        ValueError,
        OSError,
        KeyError,
        importlib.metadata.PackageNotFoundError,
    ) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
