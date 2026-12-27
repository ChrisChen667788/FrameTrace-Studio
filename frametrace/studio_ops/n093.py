import tempfile, sqlite3, io, zipfile, hashlib
from pathlib import Path
from ..production import spec, upload, text, toggle, need, result, dump
from .. import vault
from ..store import Store

SPEC = spec(
    "工作区迁移演练",
    "仅限可信小型备份，在临时副本试迁移、逐版读取并另存草稿，结束后删除副本。本机原库不作迁移写入。",
    upload("archive", "ft-vault/1 备份", ".zip"),
    text("sha", "独立取得的备份 SHA-256"),
    toggle("trusted", "已确认是本人可信的工作区备份"),
)


def run(ctx, d):
    blob = d.get("archive")
    need(
        d["trusted"] is True
        and blob
        and hashlib.sha256(blob).hexdigest() == d["sha"].strip().lower(),
        "需可信备份与正确的摘要",
    )
    need(zipfile.is_zipfile(io.BytesIO(blob)), "请上传有效备份")
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        need(
            sum(f.file_size for f in z.infolist()) <= 300000000
            and len(z.infolist()) <= 10000,
            "大包请直接在隔离主机使用 vault",
        )
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "backup.zip"
        path.write_bytes(blob)
        dest = Path(td) / "rehearsal"
        try:
            meta = vault.restore(path, dest)
            need(meta["projects"] > 0, "不接受空库")
            store = Store(dest)
            try:
                with store.tx() as db:
                    revs = list(db.execute("select pid,v from revision order by pid,v"))
                    need(
                        not db.execute("pragma foreign_key_check").fetchone(),
                        "外键失效",
                    )
                for pid, v in revs:
                    store.read(pid, v)
                base, project = store.read(pid)
                store.save(
                    pid,
                    base,
                    project.model_copy(update={"title": "演练副本"}),
                    "迁移演练",
                )
                seq, data = store.read(pid)
                need(
                    seq == base + 1
                    and data.title == "演练副本"
                    and store.read(pid, base)[1] == project,
                    "旧版读取或新修订失败",
                )
            finally:
                store.close()
            need(vault.verify(path) == meta, "原备份清单改变")
        except (sqlite3.Error, zipfile.BadZipFile, OSError) as e:
            raise ValueError("迁移演练失败，原库不受影响") from e
        a = dict(
            archive=d["sha"],
            format=meta["format"],
            projects=meta["projects"],
            revisions=len(revs),
            writes=1,
            mode="temporary",
        )
        dump(ctx, "migration.json", a)
    return result(
        f"临时副本读取 {len(revs)} 个历史版本 · 草稿另存通过",
        warnings=["仅在当前系统演练。恢复命令须使用不存在的新目录。"],
        **a,
    )
