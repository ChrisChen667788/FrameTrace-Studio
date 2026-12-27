"""Non-destructive re-edits of a frozen ordinary film. Never trust browser quotes."""

from typing import Annotated
from uuid import uuid4
from pathlib import Path
from tempfile import TemporaryDirectory
import shutil

from pydantic import Field
from .projects import Record, Shot
from .store import Stale
from .package import digest


class Row(Record):
    ref: str = Field(default="", pattern=r"^(?:S\d{2})?$")
    card: str = Field(default="", max_length=70)
    span: (
        tuple[
            Annotated[int, Field(strict=True, ge=0)],
            Annotated[int, Field(strict=True, ge=1)],
        ]
        | None
    ) = None


class Sequence(Record):
    title: str = Field(min_length=1, max_length=18)
    rows: list[Row] = Field(min_length=1, max_length=24)


def recut(original, command, pid, v):
    if original.kind != "film" or original.heat:
        raise ValueError("仅普通视频可以重排。工况算例须保持四镜联动。")
    refs = {s.id: s for s in original.shots}
    origin = f"{pid}:R{v}:"
    out = []
    for i, row in enumerate(command.rows, 1):
        sid = f"S{i:02}"
        if row.card:
            if row.ref or row.span or "\n" in row.card or "\r" in row.card:
                raise ValueError("说明卡仅接受单行新文字")
            s = Shot(
                id=sid,
                title=row.card[:14],
                text=row.card,
                narration=row.card,
                source="剪辑新增 · 待核",
                quote=row.card,
                origin=origin + "card",
            )
        else:
            if row.ref not in refs:
                raise ValueError("只可编排当前工程已有镜头")
            source = refs[row.ref]
            if row.span:
                a, b = row.span
                t = source.quote
                if (
                    source.locked
                    or source.text != t
                    or source.narration != t
                    or source.caption
                    or source.asset
                    or source.window
                    or source.motion != "auto"
                ):
                    raise ValueError(
                        "切句仅支持已解锁且未改稿、未定窗、未加素材或动效的原文镜"
                    )
                if (
                    not (0 <= a < b <= len(t) and (a > 0 or b < len(t)))
                    or (a and t[a - 1] not in "；，。！？;!?,")
                    or (b != len(t) and t[b - 1] not in "；，。！？;!?,")
                ):
                    raise ValueError("切点须在原文标点之后")
                part = t[a:b].strip()
                if not part:
                    raise ValueError("切句后没有有效内容")
                s = Shot.model_validate(
                    {
                        **source.model_dump(),
                        "id": sid,
                        "quote": part,
                        "title": part[:14],
                        "narration": part,
                        "text": part,
                        "origin": origin + f"{source.id}[{a}:{b}]",
                    }
                )
            else:
                s = source.model_copy(update=dict(id=sid, origin=origin + source.id))
        out.append(s)
    for i, s in enumerate(original.shots):
        if s.locked and [
            j for j, row in enumerate(command.rows) if row.ref == s.id
        ] != [i]:
            raise ValueError(f"{s.id} 已锁定，须在原位置保留一次")
    return type(original).model_validate(
        {**original.model_dump(), "shots": out, "title": command.title}
    )


def derive(store, pid, v, command):
    current, original = store.read(pid)
    if current != v:
        raise Stale("来源已更新，请重新打开后编排")
    project = recut(original, command, pid, v)
    dest = uuid4().hex
    with TemporaryDirectory(dir=store.root) as tmp:
        folder = Path(tmp) / "assets"
        folder.mkdir()
        for key in {s.asset for s in project.shots if s.asset}:
            src = store.root / pid / "assets" / key
            if src.is_symlink() or not src.is_file():
                raise ValueError("镜头素材缺失，请先重连")
            shutil.copyfile(src, folder / key)
            if digest(folder / key) != key.split(".")[0]:
                raise ValueError("镜头素材已改变，请重新核验")
        target = store.root / dest
        created = False
        try:
            with store.tx() as db:
                if (
                    db.execute(
                        "select max(v) from revision where pid=?", (pid,)
                    ).fetchone()[0]
                    != v
                ):
                    raise Stale("来源已更新，请重新打开后编排")
                target.mkdir()
                created = True
                folder.rename(target / "assets")
                db.execute(
                    "insert into revision(pid,v,body,reason) values(?,1,?,?)",
                    (dest, project.model_dump_json(), f"剪辑自 {pid[:8]} R{v}"),
                )
        except Exception:
            if created:
                shutil.rmtree(target, ignore_errors=True)
            raise
    return store.view(dest)


def mount(app, get_store):
    @app.post("/api/film/{pid}/{v}/sequence")
    def sequence(pid: str, v: int, command: Sequence):
        return derive(get_store(), pid, v, command)
