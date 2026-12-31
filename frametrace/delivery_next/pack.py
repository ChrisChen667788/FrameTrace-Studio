"""Role-specific reproducible handoff specimens and host-controlled packaging.

The browser input has no file paths, embedded source, executable content or
arbitrary media. The optional movie is supplied only by a local host process.
"""

from __future__ import annotations

import base64
import io
import zipfile
from functools import lru_cache

from PIL import Image, ImageDraw
from PIL import __version__ as pillow_version

from ..handoff_io import check_names, inspect_zip, sha
from ..pipeline_registry.guard import digest, encoded, need, read_json
from ..projects import Project, heat_shots
from ..runtime_next.common import fields, flag, name, number, outcome, vector
from ..runtime_next.ledger import ledger

PROFILES = {
    "watch": ("movie", "script"),
    "edit": ("movie", "script", "story", "project"),
    "rebuild": ("movie", "script", "story", "project", "recipe", "workspace"),
    "cost": ("ledger",),
}
GRANTS = {
    "viewer": {"watch"},
    "editor": {"watch", "edit", "rebuild"},
    "auditor": {"cost"},
}
FILES = {
    "movie": "preview.gif",
    "script": "lines.json",
    "story": "shots.zip",
    "project": "project.json",
    "recipe": "recipe.json",
    "workspace": "workspace.json",
    "ledger": "cost.json",
}


def _archive(contents):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_STORED) as z:
        for member, raw in sorted(contents.items()):
            z.writestr(zipfile.ZipInfo(member), raw)
    return data.getvalue()


@lru_cache(maxsize=2)
def _movie(rate):
    # Silent bounded animated schematic for the bundled heat-exchange example.
    frames = []
    for frame in range(12):
        image = Image.new("RGB", (448, 220), "#14202c")
        draw = ImageDraw.Draw(image)
        draw.text((23, 16), "COUNTERFLOW   /   Q = 20 kW", fill="#e6eff5", font_size=14)
        for y, colour, k in ((77, "#ed973f", 1), (143, "#4ec4cd", -1)):
            draw.rounded_rectangle(
                (23, y - 17, 425, y + 17),
                radius=7,
                fill="#202e40",
                outline=colour,
                width=2,
            )
            for i in range(6):
                x = 40 + ((frame * 5 * k + 60 * i) % 360)
                draw.polygon([(x, y - 6), (x + 8 * k, y), (x, y + 6)], fill=colour)
        for x in (105, 224, 343):
            draw.line((x, 99, x, 121), fill="#b9c5cf", width=2)
            draw.polygon([(x - 5, 116), (x + 5, 116), (x, 123)], fill="#b9c5cf")
        draw.text(
            (24, 183), f"COLD OUT   {30 + 20 // rate} C", fill="#4ec4cd", font_size=14
        )
        draw.text((301, 183), "COLD IN   30 C", fill="#4ec4cd", font_size=14)
        frames.append(image)
    stream = io.BytesIO()
    frames[0].save(
        stream,
        format="GIF",
        save_all=True,
        append_images=frames[1:],
        duration=80,
        loop=0,
    )
    return stream.getvalue()


def _workspace(row):
    fields(row, "scene audio layout shortcut")
    need(
        row["scene"] in ("side", "section")
        and row["layout"] in ("wide", "compact")
        and row["shortcut"] in ("default", "left"),
        "布局或场景未登记",
    )
    number(row["audio"], 0, 100)
    return row


def sample():
    return {
        "project": "unit7",
        "revision": 2,
        "contract": "rebuild",
        "role": "editor",
        "rate": 1,
        "theme": "graphite",
        "now": 100,
        "permissions": {
            k: {
                "asset": k,
                "subject": digest(["unit7", 2, 1, "graphite"]),
                "licensed": True,
                "revoked": False,
                "until": 200,
                "reference": "L" + str(i),
            }
            for i, k in enumerate(PROFILES["rebuild"], 1)
        },
        "workspace": {
            "scene": "section",
            "audio": 35,
            "layout": "wide",
            "shortcut": "default",
        },
    }


def _policy(d):
    fields(
        d,
        "project revision contract role rate theme now permissions",
        ["workspace", "billing", "expected"],
    )
    name(d["project"])
    number(d["revision"], 1)
    contract = d["contract"]
    role = d["role"]
    need(role in GRANTS and contract in PROFILES, "交付方式或接收角色错误")
    now = number(d["now"], 0, 2**40)
    number(d["rate"], 1, 2)
    need(d["theme"] in ("paper", "graphite"), "主题未登记")
    permissions = fields(d["permissions"], "", FILES.keys())
    issues = []
    if contract not in GRANTS[role]:
        issues.append("接收角色无此合同权限")
    rights = {}
    for kind in PROFILES[contract]:
        if kind not in permissions:
            issues.append(kind + " 缺少授权记录")
            continue
        entry = fields(
            permissions[kind], "asset subject licensed revoked until reference"
        )
        good = flag(entry["licensed"])
        revoked = flag(entry["revoked"])
        live = number(entry["until"], 0, 2**40) > now
        name(entry["reference"])
        if (
            entry["subject"]
            != digest([d["project"], d["revision"], d["rate"], d["theme"]])
            or entry["asset"] != kind
            or not good
            or revoked
            or not live
        ):
            issues.append(kind + " 授权无效或已撤回")
        rights[kind] = digest([d["project"], d["revision"], kind, entry])
    if contract == "rebuild":
        if "workspace" not in d:
            issues.append("缺工作区依赖")
        else:
            _workspace(d["workspace"])
    return issues, rights


def package(d, *, movie=None):
    issues, rights = _policy(d)
    scope = "角色裁剪与许可预检"
    contract = d["contract"]
    project = Project(
        kind="film",
        title="逆流换热原理",
        shots=heat_shots(d["rate"]),
        heat=d["rate"],
        theme=d["theme"],
        voice=False,
    )
    files = {}
    if not issues:
        if contract == "cost":
            if "billing" not in d:
                issues.append("缺少核账记录")
            else:
                entry = ledger(d["billing"])
                if entry["frozen"] or d["billing"]["project"] != d["project"]:
                    issues.append("账目争议或跨项目")
                else:
                    files["cost.json"] = encoded(entry)
        else:
            if movie is not None:
                need(
                    type(movie) is bytes
                    and 12 <= len(movie) <= 24 * 1024**2
                    and movie[4:8] == b"ftyp",
                    "仅接收宿主核对过的成片",
                )
                files["movie.mp4"] = movie
            else:
                files["preview.gif"] = _movie(d["rate"])
            files["lines.json"] = encoded(
                [
                    {
                        "shot": s.id,
                        "line": s.narration,
                        "caption": s.caption or s.narration,
                    }
                    for s in project.shots
                ]
            )
            if contract in ("edit", "rebuild"):
                files["project.json"] = encoded(project.model_dump())
                files["shots.zip"] = _archive(
                    {s.id + ".json": encoded(s.model_dump()) for s in project.shots}
                )
            if contract == "rebuild":
                files["recipe.json"] = encoded(
                    {
                        "schema": "ft-local/1",
                        "dependency": "Pillow==" + pillow_version,
                        "operation": "heat_shots",
                        "rate": d["rate"],
                        "theme": d["theme"],
                        "preview_only": movie is None,
                    }
                )
                files["workspace.json"] = encoded(d["workspace"])
    if issues:
        return outcome(scope, issues, artifacts=[])
    proof = {
        "schema": "ft-delivery/1",
        "contract": contract,
        "role": d["role"],
        "revision": d["revision"],
        "subject": digest([d["project"], d["revision"]]),
        "members": {k: sha(v) for k, v in files.items()},
        "licenses": rights,
        "independent_acceptance": False,
    }
    files["delivery.json"] = encoded(proof)
    files["sha256.json"] = encoded({k: sha(v) for k, v in files.items()})
    raw = _archive(files)
    seal = sha(raw)
    if d.get("expected", seal) != seal:
        return outcome(scope, ["交付内容或许可已改变，请重新核对"], artifacts=[])
    return outcome(
        scope,
        archive=seal,
        manifest=proof,
        artifacts=[
            {
                "name": "handoff-" + contract + ".zip",
                "mime": "application/zip",
                "base64": base64.b64encode(raw).decode("ascii"),
            }
        ],
    )


def reopen(raw, expected):
    """Read exactly the data-only profile, without extracting anything."""
    need(
        type(raw) is bytes and len(raw) <= 32 * 1024**2 and sha(raw) == expected,
        "交付摘要不符",
    )
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = z.infolist()
            check_names(entries)
            need(
                len(entries) == 8
                and all(x.compress_type == zipfile.ZIP_STORED for x in entries),
                "交付结构不符合重建合同",
            )
            names = set(z.namelist())
            media = "preview.gif" if "preview.gif" in names else "movie.mp4"
            expected_files = {
                "project.json",
                "shots.zip",
                "lines.json",
                "recipe.json",
                "workspace.json",
                "delivery.json",
                "sha256.json",
                media,
            }
            need(names == expected_files, "交付缺件或含无关文件")
            payload = {k: z.read(k) for k in names}
    except (zipfile.BadZipFile, OSError, RuntimeError, EOFError):
        raise ValueError("交付包已损坏") from None
    proof = read_json(payload.pop("delivery.json"))
    payload.pop("sha256.json")
    need(
        proof["contract"] == "rebuild"
        and proof["members"] == {k: sha(v) for k, v in payload.items()},
        "缺件或原件变动",
    )
    # Reject arbitrary asset links before the general importer's media layer.
    original = read_json(payload["project.json"])
    need(
        original["kind"] == "film"
        and all(not shot.get("asset") for shot in original["shots"]),
        "此模板不接受媒体引用",
    )
    project, assets, _ = inspect_zip(raw)
    recipe = fields(
        read_json(payload["recipe.json"]),
        "schema dependency operation rate theme preview_only",
    )
    need(
        recipe["schema"] == "ft-local/1"
        and recipe["dependency"] == "Pillow==" + pillow_version
        and recipe["operation"] == "heat_shots",
        "复开环境不兼容",
    )
    number(recipe["rate"], 1, 2)
    need(
        not assets
        and project.heat == recipe["rate"]
        and project.theme == recipe["theme"],
        "原生工程与配方不符",
    )
    canonical = Project(
        kind="film",
        title="逆流换热原理",
        shots=heat_shots(recipe["rate"]),
        heat=recipe["rate"],
        theme=recipe["theme"],
        voice=False,
    )
    need(
        project == canonical
        and payload["shots.zip"]
        == _archive({s.id + ".json": encoded(s.model_dump()) for s in project.shots}),
        "不接受未登记的工程内容或分镜",
    )
    need(
        recipe["preview_only"] is (media == "preview.gif")
        and proof["role"] == "editor"
        and set(proof["licenses"]) == set(PROFILES["rebuild"]),
        "交付清单或授权内容异常",
    )
    if media == "preview.gif":
        need(_movie(recipe["rate"]) == payload[media], "本机复建结果与原片不符")
    return project, _workspace(read_json(payload["workspace.json"])), proof


def derive(d):
    fields(d, "source destinations monitors", ["previous"])
    source = d["source"]
    need(source["contract"] == "rebuild", "旧合同不含复开依赖")
    result = package(source)
    if result["issues"]:
        return outcome("局部复开与跨项目复用", result["issues"], artifacts=[])
    if d.get("previous", result["archive"]) != result["archive"]:
        return outcome(
            "局部复开与跨项目复用", ["来源版本已变，请重新授权"], artifacts=[]
        )
    raw = base64.b64decode(result["artifacts"][0]["base64"])
    project, workspace, proof = reopen(raw, result["archive"])
    count = number(d["monitors"], 1, 4)
    seen = {source["project"].casefold()}
    drafts = []
    for target in vector(d["destinations"], 24, 1):
        name(target)
        need(target.casefold() not in seen, "目标重复或复用到来源项目")
        seen.add(target.casefold())
        drafts.append(
            {
                "destination": target,
                "theme": project.theme,
                "count": len(project.shots),
                "layout": workspace["layout"] if count > 1 else "compact",
                "scene": workspace["scene"],
                "audio_level": workspace["audio"],
                "shortcut": workspace["shortcut"],
                "materials": [],
                "permissions": [],
                "needs_input": True,
                "ready": False,
            }
        )
    draft = encoded({"schema": "ft-reuse/1", "drafts": drafts})
    return outcome(
        "局部复开与跨项目复用",
        source_binding=result["archive"],
        reopened_revision=proof["revision"],
        drafts=drafts,
        artifacts=[
            {
                "name": "templates.json",
                "mime": "application/json",
                "base64": base64.b64encode(draft).decode("ascii"),
            }
        ],
    )
