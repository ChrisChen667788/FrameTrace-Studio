"""Offline, closed-set project bundles. Only an explicitly pinned add-on can run."""

import fcntl
import hashlib
import os
import re
import shutil
from contextlib import contextmanager
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from ..advisor.cli import OrderError, _parse
from ..decision_next import check, names, seq, whole
from ..projects import Project
from .files import digest, emit, output


def _name(value):
    check(
        isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", value),
        "仅允许简短文件代号",
    )
    return value


def _file(root, name):
    path = root / name
    check(not path.parent.is_symlink() and not path.is_symlink(), "不得迁移符号链接")
    return path


def _read_json(path):
    check(path.is_file() and path.stat().st_size <= 8_000_000, "缺少或超出清单容量")
    with path.open("rb") as stream:
        return stream.read(8_000_001)


def _load(root, name, expected=None):
    data = _read_json(_file(root, name))
    if expected is not None:
        check(hashlib.sha256(data).hexdigest() == expected, "读取期间文件发生变化")
    return _parse(data, 8_000_000)


def _config(data):
    check(data["theme"] in ("light", "dark") and data["locale"] in ("zh", "en"))
    return {
        "theme": data["theme"],
        "locale": data["locale"],
        "schema": whole(data["schema"]),
    }


def _inventory(root, spec, *, sealed):
    check(not root.is_symlink() and root.is_dir(), "请选择本地目录")
    check(set(spec) == {"projects", "dependencies"})
    ids = names(spec["projects"])
    files = [f"projects/{_name(i)}.json" for i in ids]
    deps = {}
    expected = {}
    for dep in seq(spec["dependencies"], 0):
        check(set(dep) == {"id", "kind", "requires", "sha256"})
        name = _name(dep["id"])
        kind = dep["kind"]
        check(kind in ("plugins", "images") and name not in deps)
        deps[name] = names(dep["requires"], 0)
        path = f"{kind}/{name}" + (".tar" if kind == "images" else ".zip")
        check(re.fullmatch(r"[a-f0-9]{64}", dep["sha256"]))
        expected[path] = dep["sha256"]
        files.append(path)
    check(len({x.casefold() for x in files}) == len(files), "文件名冲突")
    issues = [
        f"{name} 缺少依赖 {r}"
        for name, req in deps.items()
        for r in req
        if r not in deps
    ]
    try:
        order = list(TopologicalSorter(deps).static_order())
    except CycleError as exc:
        order = []
        issues.append("循环依赖 " + " → ".join(exc.args[1]))
    observed = {}
    safe = None
    for name in [*files, "config.json"]:
        path = _file(root, name)
        try:
            if not path.is_file():
                issues.append("缺少 " + name)
                continue
            if name in expected:
                observed[name] = digest(path)
                if expected[name] != observed[name]:
                    issues.append("依赖摘要不符 " + name)
                continue
            # Validate the same bytes we account for. Never echo a raw validation
            # error: it can contain arbitrary text from a project or local config.
            raw = _read_json(path)
            if sealed or name != "config.json":
                observed[name] = hashlib.sha256(raw).hexdigest()
            data = _parse(raw, 8_000_000)
            if name == "config.json":
                safe = _config(data)
                if sealed and data != safe:
                    issues.append("配置包含非白名单字段 config.json")
                continue
            project = Project.model_validate(data)
        except OSError:
            issues.append("无法读取 " + name)
            continue
        except (
            OrderError,
            ValueError,
            TypeError,
            KeyError,
            RecursionError,
            OverflowError,
        ):
            issues.append("内容无效或超出容量 " + name)
            continue
        if project.reference or any(s.asset or s.origin for s in project.shots):
            issues.append("仅支持无外部素材与跨工程引用的独立工程 " + name)
    if sealed:
        allowed = (
            set(files)
            | {"config.json", "manifest.json"}
            | {Path(n).parent.name for n in files}
        )
        check(
            all(
                not f.is_symlink() and str(f.relative_to(root)) in allowed
                for f in root.rglob("*")
            ),
            "存在清单外文件",
        )
    return {"config": safe, "files": observed, "issues": issues, "order": order}


def export(source, destination, spec):
    root = Path(source)
    report = _inventory(root, spec, sealed=False)
    check(not report["issues"], " / ".join(report["issues"]))
    check(
        not Path(destination).resolve().is_relative_to(root.resolve()),
        "请将导出目录置于原件目录之外",
    )
    with output(destination) as stage:
        for name, sha in report["files"].items():
            path = stage / name
            path.parent.mkdir(exist_ok=True)
            shutil.copyfile(_file(root, name), path)
            check(digest(path) == sha, "原件已变化")
        emit(stage / "config.json", report["config"])
        report["files"]["config.json"] = digest(stage / "config.json")
        emit(
            stage / "manifest.json",
            {"format": 1, "spec": spec, "files": report["files"]},
        )
        summary = _verify(stage, report["config"]["schema"])
        check(not summary["issues"], "导出复查失败")
        return summary


def _verify(root, host):
    check(root.is_dir() and not root.is_symlink())
    manifest_path = _file(root, "manifest.json")
    check(
        manifest_path.is_file() and manifest_path.stat().st_size <= 8_000_000,
        "缺少或超出清单容量",
    )
    pin = digest(manifest_path)
    manifest = _load(root, "manifest.json", pin)
    check(set(manifest) == {"format", "spec", "files"} and manifest["format"] == 1)
    report = _inventory(root, manifest["spec"], sealed=True)
    if report["config"] is not None and report["config"]["schema"] > whole(host):
        report["issues"].append("目标版本过高")
    for name, sha in report["files"].items():
        if manifest["files"].get(name) != sha:
            report["issues"].append("文件摘要不符 " + name)
    if set(manifest["files"]) - report["files"].keys():
        report["issues"].append("清单存在额外或缺少的文件")
    report.update(
        manifest=pin,
        projects=len(manifest["spec"]["projects"]),
    )
    return report


def _plugin_review(root, pin, state):
    from .plugin_package import inspect_package
    from .plugin_runtime import plans

    spec = _load(root, "manifest.json", state["manifest"])["spec"]
    review, _ = inspect_package(root, spec["dependencies"], pin)
    review["films"] = len(plans(root, spec, state["files"]))
    return review


def _probe_installed(root, host, expected, pin, destination=None):
    from .plugin_runtime import probe

    state = _verify(root, host)
    check(not state["issues"] and expected == state["manifest"], "已安装目录清单不符")
    spec = _load(root, "manifest.json", state["manifest"])["spec"]
    report = probe(root, spec, state["files"], pin, destination)
    check(_verify(root, host) == state, "运行期间工程发生变化")
    return dict(report, manifest=expected)


def run_plugin(source, destination, host, *, expected, plugin_pin):
    source, destination = Path(source), Path(destination)
    resolved = source.resolve()
    check(not destination.resolve().is_relative_to(resolved), "请单独存放分镜输出")
    # Path(".").parent is still ".". Lock the same directory as install().
    with _lock(resolved.parent), output(destination) as stage:
        report = _probe_installed(source, host, expected, plugin_pin, stage)
        emit(stage / "receipt.json", report)
        return report


def _preview(source, target, host, plugin_pin=None):
    check(
        not target.is_symlink() and target.name not in (".", "..", ""),
        "目标不可为链接或上级目录",
    )
    a, b = source.resolve(), target.resolve()
    check(not a.is_relative_to(b) and not b.is_relative_to(a), "源和目标必须隔离")
    new = _verify(source, host)
    old = _verify(target, 10**15) if target.exists() else None
    before = old["files"] if old else {}
    after = new["files"]
    prior = old["config"] if old else None
    config = new["config"]
    common = before.keys() & after.keys()
    added = sorted(after.keys() - before.keys())
    removed = sorted(before.keys() - after.keys())
    modified = sorted(name for name in common if before[name] != after[name])
    result = {
        "applied": False,
        "independent_acceptance": False,
        "issues": new["issues"]
        + (
            ["当前目录不完整，拒绝覆盖 · " + issue for issue in old["issues"]]
            if old
            else []
        ),
        "projects": new["projects"],
        "order": new["order"],
        "before": prior,
        "after": config,
        "config_changes": {
            key: {"before": (prior or {}).get(key), "after": value}
            for key, value in (config or {}).items()
            if (prior or {}).get(key) != value
        },
        "previous": old["manifest"] if old else None,
        "manifest": new["manifest"],
        "changes": {"added": added, "removed": removed, "modified": modified},
        "changed": sorted(added + removed + modified),
        "projects_unchanged": sum(
            name.startswith("projects/") and before[name] == after[name]
            for name in common
        ),
    }
    if plugin_pin is not None:
        result.update(executed_plugins=False)
        if not result["issues"]:
            try:
                result["plugin"] = _plugin_review(source, plugin_pin, new)
            except ValueError as exc:
                result["issues"].append(str(exc))
    return result


def _preflight(source, target, host, plugin_pin, rollback, expected, previous):
    result = _preview(source, target, host, plugin_pin)
    if rollback:
        prefix = "." + target.name + ".backup-"
        if (
            not result["previous"]
            or source.resolve().parent != target.resolve().parent
            or not re.fullmatch(re.escape(prefix) + "[0-9a-f]{32}", source.name)
        ):
            result["issues"].append("请指定该目录的同级备份和当前完整安装")
    if (expected is not None and expected != result["manifest"]) or (
        previous is not None and previous != result["previous"]
    ):
        result["issues"].append("清单已变化，请重新预演")
    return result


def _verify_switched(root, host, pin, label):
    try:
        report = _verify(root, host)
    except (
        ValueError,
        OrderError,
        OSError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ) as exc:
        raise ValueError(f"切换后{label}无法复核") from exc
    check(report["manifest"] == pin, f"切换后{label}清单发生变化")
    check(not report["issues"], f"切换后{label}异常 " + " / ".join(report["issues"]))


@contextmanager
def _lock(parent):
    fd = os.open(parent, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _discard_if_unchanged(interrupted, stage, host, expected):
    """Only return a verified, unchanged copy to temporary storage for cleanup."""
    try:
        current = _verify(interrupted, host)
        if current["issues"] or current["manifest"] != expected:
            return False
        interrupted.rename(stage)
    except (
        ValueError,
        OrderError,
        OSError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ):
        return False
    return True


def install(
    source,
    target,
    host,
    *,
    apply=False,
    expected=None,
    previous=None,
    rollback=False,
    plugin_pin=None,
):
    source, target = Path(source), Path(target)
    operation = "rollback" if rollback else "restore"
    if not apply:
        result = _preflight(
            source, target, host, plugin_pin, rollback, expected, previous
        )
        return dict(result, operation=operation)
    with _lock(target.parent):
        result = _preflight(
            source, target, host, plugin_pin, rollback, expected, previous
        )
        check(not result["issues"], " / ".join(result["issues"]))
        check(
            expected == result["manifest"] and previous == result["previous"],
            "清单已变化，请重新预演",
        )
        with TemporaryDirectory(dir=target.parent) as tmp:
            stage = Path(tmp) / "staged"
            shutil.copytree(source, stage, symlinks=True)
            check(
                _preview(stage, target, host, plugin_pin) == result,
                "复制期间资料发生变化",
            )
            backup = target.with_name("." + target.name + ".backup-" + uuid4().hex)
            if previous:
                target.rename(backup)
            moved = False
            try:
                stage.rename(target)
                moved = True
                if plugin_pin is not None:
                    result["probe"] = _probe_installed(
                        target, host, expected, plugin_pin
                    )
                else:
                    _verify_switched(target, host, expected, "安装目录")
                if previous:
                    _verify_switched(backup, 10**15, previous, "备份目录")
            except BaseException as exc:
                # Detach first: a writer may still add a file right up to rename.
                # Restore the old tree before inspecting the failed copy.
                interrupted = None
                if moved:
                    candidate = target.with_name(
                        "." + target.name + ".interrupted-" + uuid4().hex
                    )
                    try:
                        interrupted = target.rename(candidate)
                    except FileNotFoundError:
                        pass
                if previous:
                    backup.rename(target)
                retained = interrupted is not None and not _discard_if_unchanged(
                    interrupted, stage, host, expected
                )
                if moved and isinstance(exc, (ValueError, OSError)):
                    detail = str(exc) if type(exc) is ValueError else "安装复核未完成"
                    restoration = "已撤回首次安装"
                    if previous:
                        try:
                            _verify_switched(target, 10**15, previous, "旧目录")
                            restoration = "已恢复旧目录"
                        except ValueError:
                            restoration = "旧目录已放回但复核失败，请停止使用并人工核对"
                    if retained:
                        restoration += "，变更目录保存在同级 .interrupted- 备份"
                    raise ValueError(f"{detail}，{restoration}") from exc
                raise
            result.update(
                applied=True,
                verified_projects=result["projects"],
                backup=str(backup) if previous else None,
                operation=operation,
                executed_plugins=plugin_pin is not None,
            )
            return result
