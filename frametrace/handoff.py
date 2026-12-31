"""Local review records, restricted hand-off copies and exchange routes."""

import json
import shutil
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import Form, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import Field

from . import handoff_course as lessons
from . import handoff_io as intake
from .handoff_io import sha
from .package import digest
from .projects import Project, Record, check
from .store import Stale


class Issue(Record):
    target: str = Field(min_length=1, max_length=48)
    frame: int = Field(default=0, ge=0, strict=True)
    level: Literal["normal", "blocker"]
    text: str = Field(min_length=1, max_length=500)


class Transition(Record):
    previous: int = Field(gt=0)
    action: Literal["close", "reopen"]
    note: str = Field(min_length=1, max_length=500)


class Review(Record):
    reviewer: str = Field(min_length=1, max_length=48)
    audience: str = Field(min_length=1, max_length=80)
    until: date
    media: Literal[True]
    technical: Literal[True]
    rights: Literal[True]
    sequence: int = Field(ge=0)
    artifact: str = Field(pattern=r"^[0-9a-f]{64}$")


class Preview(Record):
    image: str = Field(pattern=r"^[0-9a-f]{64}$")
    review_id: int = Field(gt=0)
    checked_pixels: Literal[True]


class Question(Record):
    shot: str = Field(pattern=r"^S\d{2}$")
    prompt: str = Field(min_length=1, max_length=300)
    answer: str = Field(min_length=1, max_length=600)


def setup(db):
    db.execute("""CREATE TABLE IF NOT EXISTS handoff_event(
      id INTEGER PRIMARY KEY, pid TEXT NOT NULL, v INTEGER NOT NULL, digest TEXT NOT NULL,
      kind TEXT NOT NULL, body TEXT NOT NULL, added TEXT DEFAULT CURRENT_TIMESTAMP,
      FOREIGN KEY(pid,v) REFERENCES revision(pid,v))""")
    db.execute("CREATE INDEX IF NOT EXISTS handoff_revision ON handoff_event(pid,v,id)")
    db.execute("""CREATE TABLE IF NOT EXISTS handoff_input(
      pid TEXT PRIMARY KEY, original TEXT NOT NULL, connected INTEGER NOT NULL DEFAULT 0)""")


def download(content, name, mime, extra=None):
    return Response(
        content,
        media_type=mime,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": f'attachment; filename="{name}"',
            **(extra or {}),
        },
    )


def import_bundle(store, data, expected):
    if sha(data) != expected:
        raise Stale("文件已变化，请重新核验")
    p, assets, _ = intake.inspect_zip(data)
    pid = uuid4().hex
    folder = store.root / pid
    folder.mkdir(mode=0o700)
    try:
        if assets:
            (folder / "assets").mkdir()
            for key, buf in assets.items():
                (folder / "assets" / key).write_bytes(buf)
        with store.tx() as db:
            setup(db)
            db.execute(
                "insert into revision(pid,v,body,reason) values(?,1,?,?)",
                (pid, p.model_dump_json(), "工程接管 · " + expected[:10]),
            )
            db.execute(
                "insert into handoff_input(pid,original) values(?,?)", (pid, expected)
            )
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return store.view(pid)


def source(db, pid):
    row = db.execute(
        "select original,connected from handoff_input where pid=?", (pid,)
    ).fetchone()
    return dict(row) if row else None


def reconnect(store, pid, v, data):
    buf = intake.proxy(data)
    with store.tx() as db:
        setup(db)
        link = source(db, pid)
        if not link or link["connected"]:
            raise ValueError("没有待重连的图纸")
        row = db.execute(
            "select v,body from revision where pid=? order by v desc limit 1", (pid,)
        ).fetchone()
        if not row or v != row["v"] or v != 1:
            raise Stale("原稿已变动，请重新接管原包后再连接")
        p = Project.model_validate_json(row["body"])
        if not p.reference or p.reference != sha(buf) + ".png":
            raise ValueError("图像代理指纹不一致，请提供原来上传的图片")
        target = store.root / pid / "assets"
        target.mkdir(parents=True, exist_ok=True)
        tmp = target / uuid4().hex
        tmp.write_bytes(buf)
        tmp.replace(target / p.reference)
        db.execute(
            "insert into revision(pid,v,body,reason) values(?,?,?,?)",
            (pid, v + 1, row["body"], "核实并重连原图"),
        )
        db.execute("update handoff_input set connected=? where pid=?", (v + 1, pid))
    return store.view(pid)


class Dossier:
    def __init__(self, store, db, pid, v, active=True):
        setup(db)
        latest = db.execute(
            "select max(v) from revision where pid=?", (pid,)
        ).fetchone()[0]
        if not latest:
            raise KeyError()
        if active and v != latest:
            raise Stale("已经有新的修订，请刷新后再复核")
        row = db.execute(
            """select body,status,report from revision left join build using(pid,v)
                          where pid=? and v=?""",
            (pid, v),
        ).fetchone()
        if not row:
            raise KeyError()
        self.pid, self.v, self.db = pid, v, db
        self.p = Project.model_validate_json(row["body"])
        self.movie = self.p.kind == "film"
        self.root = store.root / pid / str(v)
        self.link = source(db, pid)
        self.disconnected = bool(
            self.link and not self.link["connected"] and self.p.reference
        )
        self.report = json.loads(row["report"]) if row["status"] == "ready" else None
        self.artifact = ""
        self.block = []
        self.flags = check(self.p)
        self.evidence_id = 0
        rights = {}
        for entry in db.execute(
            "select id,data from desk_notes where pid=? and v=? and type='evidence' order by id",
            (pid, v),
        ):
            self.evidence_id = entry["id"]
            note = json.loads(entry["data"])
            rights[(note["object"], note["source"])] = note["rights"]
        if any(r != "允许展示" for r in rights.values()):
            self.block.append(
                "本版有出处仅供内部使用或授权待确认。请在项目台核对同一对象和出处的授权范围"
            )
        if self.disconnected:
            self.block.append("待重连原图")
        if not self.report:
            self.block.append("请先生成本版")
        else:
            self.artifact = (
                self.report["sha256"]
                if self.movie
                else self.report["sha256"]["model.step"]
            )
            name = "movie.mp4" if self.movie else "model.step"
            self.verify(name, self.artifact)
            if self.movie:
                self.flags += self.report.get("warnings", [])
                if self.p.voice and not self.report["audio"]:
                    self.block.append("本版缺少要求的音轨")
            elif self.flags or not self.report["passed"]:
                self.block.append("请补全尺寸定位和几何检查")
        self.events = []
        self.issues = {}
        self.questions = {}
        self.review = None
        for r in db.execute(
            "select id,kind,added,body,digest from handoff_event where pid=? and v=? order by id",
            (pid, v),
        ):
            if r["digest"] != self.artifact:
                raise ValueError("交付件与复核记录不一致")
            item = {
                "id": r["id"],
                "at": r["added"],
                "type": r["kind"],
                **json.loads(r["body"]),
            }
            self.events.append(item)
            self.fold(item)
        if any(
            not x["closed"] and x["level"] == "blocker" for x in self.issues.values()
        ):
            self.block.append("存在未关闭的阻断问题")
        if self.review and self.review.get("evidence_id", 0) != self.evidence_id:
            self.review = None
        if self.review and date.fromisoformat(self.review["until"]) < date.today():
            self.review = None

    def fold(self, item):
        kind = item["type"]
        if kind == "issue":
            self.issues[item["id"]] = {
                **item,
                "closed": False,
                "changes": [],
                "latest": item["id"],
            }
            self.review = None
        if kind in ("close", "reopen"):
            issue = self.issues[item["issue"]]
            issue["closed"] = kind == "close"
            issue["changes"].append(item)
            issue["latest"] = item["id"]
            self.review = None
        if kind == "review":
            self.review = item
        if kind == "revoke":
            self.review = None
        if kind == "question":
            self.questions[item["id"]] = item
        if kind == "remove":
            self.questions.pop(item["question"], None)

    def verify(self, name, expected):
        file = self.root / name
        if not file.is_file() or file.is_symlink() or digest(file) != expected:
            raise ValueError("交付件缺失或指纹不符 · " + name)

    def require(self, movie=False):
        if not self.artifact:
            raise ValueError("本版尚未生成")
        if movie and not self.movie:
            raise ValueError("仅讲解视频可创建课程")

    def append(self, kind, data):
        self.require()
        self.db.execute(
            "insert into handoff_event(pid,v,digest,kind,body) values(?,?,?,?,?)",
            (
                self.pid,
                self.v,
                self.artifact,
                kind,
                json.dumps(data, ensure_ascii=False),
            ),
        )
        return {"ok": True}

    @property
    def sequence(self):
        return self.events[-1]["id"] if self.events else 0

    def state(self):
        return {
            "issues": list(self.issues.values()),
            "questions": list(self.questions.values()),
            "review": self.review,
            "block": self.block,
            "flags": self.flags,
            "artifact": self.artifact,
            "sequence": self.sequence,
            "source": self.link,
            "relink": self.disconnected,
            "today": date.today().isoformat(),
            "photo": self.movie or (self.root / "studio.png").is_file(),
            "exports": [x for x in self.events if x["type"] == "display"],
        }

    def add_issue(self, issue):
        self.require()
        details = issue.model_dump()
        if self.movie:
            row = next(
                (item for item in self.report["shots"] if item["id"] == issue.target),
                None,
            )
            if not row or issue.frame >= row["end_frame"] - row["start_frame"]:
                raise ValueError("镜头或镜内帧超出本版范围")
            details["absolute"] = row["start_frame"] + issue.frame
        else:
            if (
                issue.frame
                or issue.target not in self.p.params
                or issue.target in ("kind", "unit")
            ):
                raise ValueError("请定位到本件的标称尺寸")
            details["value"] = self.p.params[issue.target]
        return self.append("issue", details)

    def transition(self, ident, body):
        item = self.issues.get(ident)
        if not item:
            raise KeyError()
        if body.previous != item["latest"] or item["closed"] != (
            body.action == "reopen"
        ):
            raise Stale("问题状态已变动，请重新读取记录")
        return self.append(body.action, {"issue": ident, "note": body.note})

    def approve(self, review):
        if self.block:
            raise ValueError("、".join(self.block))
        if self.review:
            raise ValueError("请先撤回已有确认")
        if review.sequence != self.sequence or review.artifact != self.artifact:
            raise Stale("复核记录已变动，请重新核对")
        if not date.today() <= review.until <= date.today() + timedelta(days=365):
            raise ValueError("有效期从本机当日起，最长 365 天")
        return self.append(
            "review",
            {**review.model_dump(mode="json"), "evidence_id": self.evidence_id},
        )

    def authorize(self, name, audience, hashes):
        """Recheck every response against the current rights ledger, including raw parents."""
        from .egress8 import inspect, keys, schema

        if audience not in ("internal", "external"):
            raise ValueError("受众须为 internal 或 external")
        sources = keys(self.p) | set(hashes)
        if self.artifact:
            sources.add(self.artifact)
        if self.link:
            sources.add(self.link["original"])
        if self.db.execute(
            "select 1 from sqlite_master where type='table' and name='art_sources'"
        ).fetchone():
            edges = {}
            for image, origin in self.db.execute(
                "select asset,source from art_sources where pid=?", (self.pid,)
            ):
                edges.setdefault(image, set()).add(origin)
            pending = list(sources)
            while pending:
                new = edges.get(pending.pop(), set()) - sources
                pending.extend(new)
                sources.update(new)
        schema(self.db)
        issues = inspect(self.db, sources, [], audience == "external")
        if issues:
            label = "外部" if audience == "external" else "内部"
            raise ValueError(
                f"{name} · {label}受众不可下载 · {issues[:4]}。请核实原件及派生件授权，或更换素材重建。"
            )
        return sources

    def image(self, audience="internal", *, display=False):
        self.require()
        if self.movie:
            label = "poster.jpg"
            index = self.root / "sha256.json"
            if not index.is_file() or index.is_symlink():
                raise ValueError("缺少版本指纹表")
            expected = json.loads(index.read_bytes()).get(label)
            self.verify(label, expected)
        else:
            label = "studio.png"
            photo = self.root / "photo.json"
            if not photo.is_file() or photo.is_symlink():
                raise ValueError("请先完成本版棚拍")
            provenance = json.loads(photo.read_bytes())
            if provenance["mesh_sha256"] != self.report["sha256"]["model.glb"]:
                raise ValueError("照片和网格不能对应")
            expected = provenance["png_sha256"]
            self.verify(label, expected)
        original = (self.root / label).read_bytes()
        if sha(original) != expected:
            raise ValueError("图片在读取过程中发生变化")
        buf = intake.proxy(original)
        hashes = {expected, sha(buf)}
        if not self.movie:
            hashes.add(provenance["mesh_sha256"])
        sources = self.authorize(
            "display.png" if display else "preview.png", audience, hashes
        )
        return (buf, sources) if display else buf

    def export(self, preview, audience="internal"):
        if self.block or not self.review or self.review["id"] != preview.review_id:
            raise Stale("请完成当版有效的本地自检")
        buf, sources = self.image(audience, display=True)
        if sha(buf) != preview.image:
            raise Stale("预览图已变化，请重新核对")
        self.db.execute(
            "insert into outbound8(pid,v,object,audience,status,hashes) values(?,?,?,?,?,?)",
            (
                self.pid,
                self.v,
                "display.png",
                audience,
                "已放行",
                json.dumps(sorted(sources)),
            ),
        )
        self.append("display", {"review_id": preview.review_id, "image": preview.image})
        return download(buf, "display.png", "image/png")

    def course(self, audience="internal"):
        self.require(movie=True)
        manifest = self.root / "sha256.json"
        if not manifest.is_file():
            raise ValueError("缺少校验清单")
        if audience != "internal":
            raise ValueError("course.zip 仅供内部复课，外部受众请另行制作已授权副本")
        if manifest.is_symlink():
            raise ValueError("清单不能为链接")
        caption = json.loads(manifest.read_bytes()).get("captions.srt")
        self.verify("captions.srt", caption)
        files = lessons.lesson(self.p, self.report, self.root, caption_sha256=caption)
        if sha(files["movie.mp4"]) != self.artifact:
            raise ValueError("打包期间影片已改变")
        raw, key = lessons.archive(files)
        self.authorize(
            "course.zip",
            audience,
            {caption, key, sha(raw), *(sha(b) for b in files.values())},
        )
        return raw, key

    def receipt(self):
        self.require()
        # The evidence log intentionally omits question content and all answers.
        events = [
            {k: v for k, v in row.items() if k not in ("answer", "prompt")}
            for row in self.events
        ]
        checks = {
            k: self.report[k]
            for k in (
                "passed",
                "frames",
                "audio_status",
                "fps",
                "max_error_mm",
                "decision",
                "hole_count",
            )
            if k in self.report
        }
        return {
            "pid": self.pid,
            "revision": self.v,
            "artifact_sha256": self.artifact,
            "local_review": bool(self.review and not self.block),
            "customer_approved": False,
            "blockers": self.block,
            "checks": checks,
            "events": events,
        }


def mount(app, get_store):
    api = "/api/handoff"
    path = api + "/{pid}/{v}"

    @contextmanager
    def dossier(pid, v, active=True):
        store = get_store()
        with store.tx() as db:
            yield Dossier(store, db, pid, v, active)

    @app.post(api + "/inspect")
    def inspect(file: UploadFile):
        return intake.inspect_file(
            intake.read_upload(file), Path(file.filename or "").suffix.lower()
        )

    @app.post(api + "/import")
    def receive(file: UploadFile, expected: str = Form()):
        return import_bundle(get_store(), intake.read_upload(file), expected)

    @app.get(api + "/verifier.py")
    def tool():
        return FileResponse(
            Path(__file__).with_name("handoff_verify.py"),
            media_type="text/plain",
            filename="verify_course.py",
        )

    @app.post(path + "/relink")
    def link(pid: str, v: int, file: UploadFile):
        return reconnect(get_store(), pid, v, intake.read_upload(file))

    @app.get(path)
    def state(pid: str, v: int):
        with dossier(pid, v) as record:
            return record.state()

    @app.post(path + "/issues")
    def issue(pid: str, v: int, body: Issue):
        with dossier(pid, v) as record:
            return record.add_issue(body)

    @app.post(path + "/issues/{ident}")
    def change(pid: str, v: int, ident: int, body: Transition):
        with dossier(pid, v) as record:
            return record.transition(ident, body)

    @app.post(path + "/review")
    def review(pid: str, v: int, body: Review):
        with dossier(pid, v) as record:
            return record.approve(body)

    @app.post(path + "/review/{ident}/revoke")
    def revoke(pid: str, v: int, ident: int):
        with dossier(pid, v) as record:
            if not record.review or record.review["id"] != ident:
                raise Stale("本项复核已失效")
            return record.append("revoke", {"review_id": ident})

    @app.get(path + "/preview")
    def preview(pid: str, v: int, audience: str = "internal"):
        with dossier(pid, v) as record:
            buf = record.image(audience)
            return Response(
                buf,
                media_type="image/png",
                headers={
                    "X-Image-SHA256": sha(buf),
                    "Cache-Control": "private, no-store",
                },
            )

    @app.post(path + "/preview")
    def display(pid: str, v: int, body: Preview, audience: str = "internal"):
        with dossier(pid, v) as record:
            return record.export(body, audience)

    @app.get(path + "/course.zip")
    def course(pid: str, v: int, audience: str = "internal"):
        with dossier(pid, v) as record:
            blob, key = record.course(audience)
            return download(
                blob, "course.zip", "application/zip", {"X-Manifest-SHA256": key}
            )

    @app.post(path + "/questions")
    def question(pid: str, v: int, body: Question):
        with dossier(pid, v) as record:
            record.require(movie=True)
            if not any(s.id == body.shot for s in record.p.shots):
                raise ValueError("镜号不属于本课")
            return record.append("question", body.model_dump())

    @app.post(path + "/questions/{ident}/remove")
    def remove(pid: str, v: int, ident: int):
        with dossier(pid, v) as record:
            if ident not in record.questions:
                raise KeyError()
            return record.append("remove", {"question": ident})

    @app.get(path + "/worksheet/{audience}")
    def sheet(pid: str, v: int, audience: str):
        with dossier(pid, v) as record:
            record.require(movie=True)
            html = lessons.worksheet(audience, record.p, record.questions.values())
            record.authorize(audience + ".html", "internal", {sha(html)})
            return download(html, audience + ".html", "text/html")

    @app.get(path + "/receipt.json")
    def receipt(pid: str, v: int):
        with dossier(pid, v, active=False) as record:
            blob = json.dumps(record.receipt(), ensure_ascii=False, indent=2).encode(
                "utf-8"
            )
            record.authorize("receipt.json", "internal", {sha(blob)})
            return download(blob, "receipt.json", "application/json")
