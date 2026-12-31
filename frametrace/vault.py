"""Full local workspaces for one operator. Only restore trusted private archives."""

from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import closing
from hashlib import sha256
import zipfile, json, sqlite3, stat, os, argparse, shutil

META = "workspace-manifest.json"
MAX = 16 * 1024**3


def _hash(stream):
    h = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        h.update(block)
    return h.hexdigest()


def _check_db(db):
    if db.execute("pragma quick_check").fetchone()[0] != "ok":
        raise ValueError("数据库未通过完整性检查")
    if db.execute(
        "select 1 from build where status in ('queued','running')"
    ).fetchone():
        raise ValueError("尚有构建任务，请等完成后再备份")
    return db.execute("select count(distinct pid) from revision").fetchone()[0]


def _check_snapshot(db, z, meta):
    """The ZIP inventory proves what arrived, not what the workspace required."""
    if _check_db(db) != meta["projects"]:
        raise ValueError("项目数与清单不符")
    from .production_lab.integrity import check_snapshot

    check_snapshot(db)
    files = meta["files"]

    def require(key, expected=None):
        if key not in files:
            raise ValueError(f"备份缺少 {key}，请先重连素材或恢复该版文件")
        if expected is not None and files[key] != expected:
            raise ValueError(f"备份内容与工程记录不一致 {key}")

    def assets(pid, version, project):
        for name in [project.get("reference")] + [
            s.get("asset") for s in project.get("shots", [])
        ]:
            if name:
                try:
                    require(f"{pid}/assets/{name}", name.split(".")[0])
                except ValueError as e:
                    raise ValueError(f"R{version} {e}") from e

    # Read the manifest generated alongside each build, including alpha.1 builds.
    # Older projects need not have later sidecars, draft tables or shot fields.
    for pid, v, body, status, report in db.execute(
        "select pid,v,body,status,report from revision left join build using(pid,v)"
    ):
        p = json.loads(body)
        assets(pid, v, p)
        if status != "ready":
            continue
        prefix = f"{pid}/{v}/"
        main = "movie.mp4" if p["kind"] == "film" else "model.step"
        digest = json.loads(report or "{}").get("sha256")
        if isinstance(digest, dict):
            digest = digest.get(main)
        require(prefix + main, digest)
        require(prefix + "bundle.zip")
        index = prefix + "sha256.json"
        require(index)
        if z.getinfo(index).file_size > 32000000:
            raise ValueError(f"工程清单过大 {index}")
        items = json.loads(z.read(index))
        if not isinstance(items, dict) or main not in items or not digest:
            raise ValueError(f"工程主件摘要缺失 {prefix}{main}")
        for name, expected in items.items():
            require(prefix + name, expected)
    if db.execute(
        "select 1 from sqlite_master where type='table' and name='desk_notes'"
    ).fetchone():
        for pid, v, data in db.execute(
            "select pid,v,data from desk_notes where type='draft'"
        ):
            assets(pid, v, json.loads(data)["data"])

    if db.execute(
        "select 1 from sqlite_master where type='table' and name='studio_run'"
    ).fetchone():
        for pid, rid, file_index in db.execute("select pid,rid,files from studio_run"):
            for f in json.loads(file_index):
                require(f"{pid}/studio/{rid}/{f['name']}", f["sha256"])


def verify(archive):
    with zipfile.ZipFile(archive) as z:
        allfiles = z.infolist()
        names = z.namelist()
        if len(set(x.casefold() for x in names)) != len(names) or len(names) > 150000:
            raise ValueError("清单有重名或文件过多")
        if (
            META not in names
            or "workspace.sqlite" not in names
            or z.getinfo(META).file_size > 32000000
        ):
            raise ValueError("缺少有效工作区清单")
        if sum(x.file_size for x in allfiles) > MAX:
            raise ValueError("单一备份不能超过 16 GiB")
        meta = json.loads(z.read(META))
        if meta.get("format") != "ft-vault/1" or set(meta["files"]) != set(names) - {
            META
        }:
            raise ValueError("包内容与清单不符")
        for x in allfiles:
            k = x.filename
            if (
                "\\" in k
                or ":" in k
                or any(t in ("", "..", ".") for t in k.split("/"))
                or stat.S_ISLNK(x.external_attr >> 16)
            ):
                raise ValueError("备份中含不支持的目录项")
            if k != META:
                with z.open(x) as f:
                    if _hash(f) != meta["files"][k]:
                        raise ValueError("备份内容已变化")
        # Verify exactly the snapshot in this archive, never the live workspace.
        with TemporaryDirectory() as temp:
            snapshot = Path(temp) / "workspace.sqlite"
            with z.open(snapshot.name) as src, snapshot.open("xb") as dst:
                shutil.copyfileobj(src, dst)
            with closing(
                sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)
            ) as db:
                _check_snapshot(db, z, meta)
        return meta


def backup(root, archive):
    root = Path(root).resolve()
    archive = Path(archive).absolute()
    if archive.resolve().is_relative_to(root) or archive.exists():
        raise ValueError("目标必须在工作区外且不存在")
    dbpath = root / "workspace.sqlite"
    if dbpath.is_symlink() or not dbpath.is_file():
        raise ValueError("缺少正常的工作区数据库")
    archive.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=archive.parent) as tmp:
        tmp = Path(tmp)
        bundle = tmp / "backup"
        with (
            closing(sqlite3.connect(dbpath.as_uri() + "?mode=ro", uri=True)) as db,
            closing(sqlite3.connect(tmp / dbpath.name)) as dst,
        ):
            db.execute("begin")
            count = _check_db(db)
            db.backup(dst)
        picks = {"workspace.sqlite": tmp / dbpath.name}
        for p in root.rglob("*"):
            rel = p.relative_to(root)
            if p.is_symlink():
                raise ValueError("工作区含符号链接，请检查来源")
            if p.is_dir() and p.name.startswith("tmp"):
                raise ValueError("发现临时输出目录，请等制作完成再备份")
            if (
                not p.is_file()
                or "cache" in rel.parts
                or rel.name
                in (
                    "workspace.sqlite",
                    "workspace.sqlite-wal",
                    "workspace.sqlite-shm",
                    "workspace.sqlite-journal",
                    ".DS_Store",
                )
            ):
                continue
            picks[rel.as_posix()] = p
        files = {}
        with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            for k, p in picks.items():
                with p.open("rb") as f:
                    files[k] = _hash(f)
                z.write(p, k)
            z.writestr(
                META, json.dumps(dict(format="ft-vault/1", projects=count, files=files))
            )
        os.chmod(bundle, 0o600)
        result = verify(bundle)
        os.link(bundle, archive)
        return result


def restore(archive, dest):
    dest = Path(dest).absolute()
    if dest.exists() or dest.is_symlink():
        raise ValueError("恢复必须指定一个不存在的新目录")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        tmp = Path(tmp)
        local = tmp / "data.zip"
        shutil.copyfile(archive, local)
        meta = verify(local)
        stage = tmp / "workspace"
        stage.mkdir(mode=0o700)
        with zipfile.ZipFile(local) as z:
            for name in meta["files"]:
                out = stage / name
                out.parent.mkdir(exist_ok=True, parents=True)
                with z.open(name) as f, out.open("xb") as o:
                    shutil.copyfileobj(f, o)
        with closing(sqlite3.connect(stage / "workspace.sqlite")) as db:
            if _check_db(db) != meta["projects"]:
                raise ValueError("项目数与清单不符")
        if dest.exists():
            raise ValueError("目标已存在")
        stage.rename(dest)
        return meta


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ["backup", "verify", "restore"]:
        p = sub.add_parser(action)
        p.add_argument("source")
        if action != "verify":
            p.add_argument("target")
    args = parser.parse_args()
    try:
        result = (
            verify(args.source)
            if args.action == "verify"
            else (restore if args.action == "restore" else backup)(
                args.source, args.target
            )
        )
        print("通过", result["projects"], "个项目", len(result["files"]), "个文件")
    except (ValueError, OSError, sqlite3.Error, zipfile.BadZipFile) as e:
        parser.error(str(e))
