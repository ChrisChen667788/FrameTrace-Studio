"""Reopen authenticated FrameTrace projects with our installed offline worker only."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFont

from . import blend_bundle as bundle
from .blend_bundle import ROOT, WORKER, digest, encode
from .production import need
from .version import VERSION

SCRIPT = Path(__file__).with_name("blend_worker.py")
ARCHIVE = "handoff.zip"


def validate_label(label, assets):
    need(
        type(label) is str
        and label.isprintable()
        and label.strip() == label
        and 1 <= len(label) <= 64,
        "请填写 1 到 64 个可见字符，首尾不留空格",
    )
    font = assets.get("label.ttf", assets.get("label.otf"))
    if font is None:
        need(
            label.isascii(),
            "内置字体只用于英文、数字和半角符号，中文标签请在打包时提供获准字体",
        )
        return
    need(
        0 < len(font) <= 12 * bundle.MIB and font[:4] in (b"OTTO", b"\x00\x01\x00\x00"),
        "请使用 12 MiB 以内的 TTF 或 OTF 单字体",
    )
    try:
        face = ImageFont.truetype(BytesIO(font), size=52)

        def bitmap(c):
            mask = face.getmask(c, mode="L")
            return mask.size, bytes(mask)

        missing = bitmap("\U0010ffff")
        for c in sorted(set(label) - {" "}):
            mask = bitmap(c)
            need(mask != missing and any(mask[1]), f"字体缺少标签字形 · {c}")
    except (OSError, OverflowError) as exc:
        raise ValueError("无法读取标签字体，请换用可嵌入的单字体文件") from exc


def validate_surface(raw):
    need(0 < len(raw) <= 6 * bundle.MIB, "请使用 6 MiB 以内的表面贴图")
    try:
        with Image.open(BytesIO(raw), formats=("PNG",)) as im:
            need(
                im.mode == "RGB"
                and im.n_frames == 1
                and max(im.size) <= 4096
                and im.width * im.height <= 12_000_000,
                "仅支持单帧 RGB PNG，最长边 4096，至多 1200 万像素",
            )
            im.verify()
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("无法读取表面贴图，请核对 PNG") from exc


def worker(mode, source, *, label=None, assets=None, scratch=None, surface_change=None):
    """Do not call on user-provided .blend files. The caller must verify the bundle first."""
    binary = (
        shutil.which("blender") or "/Applications/Blender.app/Contents/MacOS/Blender"
    )
    need(Path(binary).is_file(), "未找到本机 Blender。仍可核对交接包及按摘要找回文件。")
    with tempfile.TemporaryDirectory(dir=scratch) as td:
        base = Path(td).resolve()
        src = base / "input.blend"
        dst = base / "output.blend"
        report = base / "report.json"
        src.write_bytes(source)
        job = {
            "source": str(src),
            "mode": mode,
            "target": str(dst),
            "report": str(report),
            "label": label,
        }
        script = SCRIPT
        if mode == "retexture":
            from . import blend_texture

            need(
                assets and set(assets) == {blend_texture.NAME} and surface_change,
                "仅支持替换主表面贴图",
            )
            script = blend_texture.SCRIPT
            job["old_sha256"] = surface_change["old_sha256"]
            job["size"] = surface_change["size"]
        for name, raw in (assets or {}).items():
            need(
                name in bundle.OPTIONAL and mode in {"build", "retexture"},
                "无效打包附件",
            )
            (base / name).write_bytes(raw)
            job["texture" if name == "surface.png" else "font"] = name
        (base / "job.json").write_bytes(encode(job))
        env = {
            k: os.environ[k]
            for k in ("PATH", "LANG", "LC_ALL", "SYSTEMROOT")
            if k in os.environ
        }
        env.update(
            {k: str(base) for k in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP")}
        )
        try:
            subprocess.run(
                [
                    binary,
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--offline-mode",
                    "--threads",
                    "2",
                    "--python-exit-code",
                    "1",
                    "--python",
                    str(script.resolve()),
                    "--",
                    str(base / "job.json"),
                ],
                check=True,
                timeout=180,
                env=env,
                cwd=base,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            data = json.loads(report.read_bytes())
            native = src.read_bytes() if mode == "inspect" else dst.read_bytes()
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
            raise ValueError(
                "本地 Blender 复核失败。请检查版本、机位是否各异、标记字体与外链，原件保持不变。"
            ) from exc
        need(native and not data["external"], "原生工程仍有外部依赖，请补齐后重试")
        need(
            data["materials"] and data["fonts"] and data["meshes"] and data["lamps"],
            "缺少必要的材质、字体、灯光或主体",
        )
        return native, data


def compare(expected, actual, label):
    need(actual["label"] == label, "标签回读与要求不一致")
    need(
        actual["blender"] == expected["blender"],
        "Blender 版本与交接记录不符，请在匹配的版本上复开",
    )
    changed = sorted(
        k
        for k in expected.keys() | actual.keys()
        if k != "label"
        and (
            k not in actual
            or k not in expected
            or encode(expected[k]) != encode(actual[k])
        )
    )
    need(
        not changed, "复开差异 · " + "、".join(changed) + "。请保留原包并核对工程环境。"
    )


def check_scene(scene, files):
    recipe = json.loads(files["recipe.json"])
    need(recipe["mesh_sha256"] == digest(files["model.glb"]), "网格与摄影配方不匹配")
    count = len(recipe["track"])
    need(
        8 <= count <= 288 and scene["frame_start"] == 1 and scene["frame_end"] == count,
        "帧范围与原轨道不一致",
    )
    need(
        len(scene["cameras"]) == 8 and not scene["external"],
        "需要八个独立机位且外部依赖均已解决",
    )
    for i, camera in enumerate(scene["cameras"]):
        n = round(i * (count - 1) / 7)
        need(
            camera["name"] == f"FT_CAM_{i + 1:02d}"
            and camera["frame"] == n + 1
            and abs(camera["lens"] - recipe["track"][n]["lens"]) < 1e-4,
            "机位编号、帧位或焦距与原轨道不符",
        )
    need(
        len({encode(c["matrix"]) for c in scene["cameras"]}) == 8,
        "轨道无法分出八个不同机位",
    )
    for name in files.keys() & bundle.OPTIONAL:
        kind = "image:" if name == "surface.png" else "font:"
        need(
            any(
                k.startswith(kind) and v == digest(files[name])
                for k, v in scene["packed_sha256"].items()
            ),
            "贴图或字体未按原件打包，请核对许可与文件",
        )


def create(source, mesh, recipe, label, assets, scratch):
    validate_label(label, assets)
    if "surface.png" in assets:
        validate_surface(assets["surface.png"])
    native, built = worker("build", source, label=label, assets=assets, scratch=scratch)
    # No external attachments or original source travel into the second process.
    _, actual = worker("inspect", native, scratch=scratch)
    compare(built, actual, label)
    versions = {
        "schema": "frametrace.native/1",
        "blender": actual["blender"],
        "frametrace": VERSION,
        "python": sys.version.split()[0],
        "worker_sha256": digest(SCRIPT.read_bytes()),
    }
    files = {
        "model.glb": mesh,
        "recipe.json": encode(recipe),
        "source.blend": source,
        ROOT: native,
        "scene.json": encode(actual),
        "versions.json": encode(versions),
        WORKER: SCRIPT.read_bytes(),
        **assets,
    }
    check_scene(actual, files)
    return files


def reopen(files, scratch, label=None):
    """Only called after full digest verification with a separately trusted anchor."""
    original = json.loads(files["scene.json"])
    versions = json.loads(files["versions.json"])
    need(
        versions["schema"] == "frametrace.native/1"
        and versions["worker_sha256"]
        == digest(files[WORKER])
        == digest(SCRIPT.read_bytes()),
        "脚本版本不匹配。请用对应版本的镜证复开，勿运行包内代码。",
    )
    need(versions["blender"] == original["blender"], "交接包声明的 Blender 版本不一致")
    check_scene(original, files)
    _, before = worker("inspect", files[ROOT], scratch=scratch)
    compare(original, before, original["label"])
    if label is None:
        return files
    validate_label(label, files)
    need(label != original["label"], "新标签与原文相同，未生成重复副本")
    native, edited = worker("edit", files[ROOT], label=label, scratch=scratch)
    compare(original, edited, label)
    _, after = worker("inspect", native, scratch=scratch)
    compare(original, after, label)
    check_scene(after, files)
    return {**files, ROOT: native, "scene.json": encode(after)}


def seal(files):
    scene = json.loads(files["scene.json"])
    index = bundle.manifest(files, scene)
    raw = bundle.pack({**files, bundle.INDEX: index})
    _, check, _ = bundle.read(raw, digest(index))
    need(check["ok"], "交接包写后校验未通过")
    return raw, check, index


def emit(folder, files, raw, check, index, *, reopened, wrote, previous=None):
    """Write a new delivery or a data-only diagnostic. Never publish a failed archive."""
    scene = None
    if check["ok"]:
        scene = json.loads(files["scene.json"])
    data = {
        "manifest_sha256": digest(index),
        "archive_sha256": digest(raw),
        "state": check["state"],
        "verified_members": len(check["verified"]),
        "required_members": len(check["required"]),
        "restored": check["restored"],
        "reopened": reopened,
        "source_hashes": sorted({digest(data) for data in files.values()}),
        "independent_acceptance": False,
        "manufacturing_approved": False,
        "internal_only": True,
    }
    if previous is not None:
        data["parent_manifest_sha256"] = previous
    if scene:
        data.update(
            label=scene["label"],
            blender=scene["blender"],
            cameras=len(scene["cameras"]),
        )
    if wrote:
        need(check["ok"], "存在依赖缺口，不能交接")
        (folder / ARCHIVE).write_bytes(raw)
        (folder / bundle.INDEX).write_bytes(index)
        if reopened:
            (folder / ROOT).write_bytes(files[ROOT])
            (folder / "scene.json").write_bytes(files["scene.json"])
    (folder / "audit.json").write_bytes(encode(check))
    (folder / "receipt.json").write_bytes(encode(data))
    return data


def process(
    folder,
    raw,
    anchor,
    *,
    backup=None,
    inspect=False,
    label=None,
    texture=None,
    consent=False,
    texture_receipt=None,
):
    if texture is not None:
        need(consent is True, "请确认新贴图和原包均已授权内部交接")
        need(backup is None and not inspect and label is None, "更换贴图需单独执行")
    need(
        not (backup is not None and (inspect or label is not None)),
        "请先按摘要修复，再另行复开",
    )
    change = None
    input_digest = digest(raw)
    files, check, index = bundle.read(raw, anchor, backup)
    wrote = backup is not None
    parent = None
    reopened = False
    if wrote:
        raw = bundle.pack({**files, bundle.INDEX: index})
        # Preserve exactly what was repaired for the audit log.
        _, post, _ = bundle.read(raw, digest(index))
        need(post["ok"], "修复包写后复核失败")
    elif check["ok"] and texture is not None:
        from . import blend_texture

        if texture_receipt is not None:
            blend_texture.check_receipt(files, texture_receipt)
        files, change = blend_texture.replace(files, texture, folder)
        parent = digest(index)
        raw, check, index = seal(files)
        reopened = wrote = True
    elif check["ok"] and (inspect or label is not None):
        files = reopen(files, folder, label=label)
        reopened = True
        if label is not None:
            parent = digest(index)
            raw, check, index = seal(files)
            wrote = True
    data = emit(
        folder,
        files,
        raw,
        check,
        index,
        reopened=reopened,
        wrote=wrote,
        previous=parent,
    )
    if wrote:
        data["source_archive_sha256"] = input_digest
        if change is not None:
            data["texture_change"] = change
        if backup is not None:
            data["backup_sha256"] = digest(backup)
        (folder / "receipt.json").write_bytes(encode(data))
    return data, check


def _anchor(ctx, sha):
    """Resolve only a local native export or re-label receipt from this revision."""
    from .egress8 import check_run
    from .workbench import unpack

    with ctx.store.tx() as db:
        row = db.execute(
            """select * from studio_run where pid=? and v=? and op='v301'
            and json_extract(result,'$.data.created_manifest')=?
            order by seq desc limit 1""",
            (ctx.pid, ctx.v, sha),
        ).fetchone()
    need(row, "当前工程修订没有这份交接清单的生成回执，请选回出包版本")
    parent = unpack(row)
    check_run(ctx.store, parent)
    ctx.dependencies[parent["rid"]] = parent
    return sha


def _clearance(ctx, hashes):
    from .egress8 import inspect

    with ctx.store.tx() as db:
        problems = inspect(db, hashes, [])
    need(not problems, "素材授权已过期或被撤回，请更换原件")


def build_local(ctx, d):
    from .studio_ops import v301
    from .studio_ops.v300 import get

    assets = {}
    if d.get("font"):
        suffix = Path(d["font_name"]).suffix.lower()
        need(suffix in (".ttf", ".otf"), "请选 TTF 或 OTF 字体")
        assets["label" + suffix] = d["font"]
    if d.get("texture"):
        assets["surface.png"] = d["texture"]
    recipe = v301.base(ctx, d, get(ctx)["track"])
    need(
        len(recipe["track"]) >= 8,
        "八机位交接至少需要 8 帧，请调整 V300 轨道或仅导出原生动画",
    )
    _clearance(ctx, [recipe["mesh_sha256"], *(digest(raw) for raw in assets.values())])
    validate_label(d["label"], assets)
    if "surface.png" in assets:
        validate_surface(assets["surface.png"])
    with tempfile.TemporaryDirectory(dir=ctx.out) as td:
        tmp = Path(td)
        v301.invoke(ctx, recipe, tmp, export=True)
        files = create(
            (tmp / "camera.blend").read_bytes(),
            (tmp / "source.glb").read_bytes(),
            recipe,
            d["label"],
            assets,
            ctx.out,
        )
    raw, check, index = seal(files)
    return emit(ctx.out, files, raw, check, index, reopened=True, wrote=True), check


def run(ctx, d):
    from .production import result
    from .studio_ops.v301 import BUILD, CHECK, EDIT, REPAIR

    mode = d["mode"]
    need(mode in {BUILD, EDIT, CHECK, REPAIR}, "未知交接操作")
    if mode != CHECK:
        need(d.get("consent") is True, "请确认模型、字体与贴图允许随原文件在内部交接")
    if mode == BUILD:
        data, check = build_local(ctx, d)
    else:
        need(d.get("archive"), "请选择从当前修订生成的 handoff.zip")
        if mode == REPAIR:
            need(d.get("backup"), "请另选提供完整候选的备份 ZIP")
        data, check = process(
            ctx.out,
            d["archive"],
            lambda sha: _anchor(ctx, sha),
            backup=d.get("backup") if mode == REPAIR else None,
            label=d["label"] if mode == EDIT else None,
        )
    _clearance(ctx, data["source_hashes"])
    if data["reopened"]:
        data["created_manifest"] = data["manifest_sha256"]
    info = []
    if not check["ok"]:
        title = f"已拦截 · {len(check['issues'])} 项文件异常"
        info.append(
            "原包未改动。缺件或摘要不符时，请选择按摘要找回并提供备份。多余文件请先移除。"
        )
        translations = {
            "missing": "缺失",
            "mismatch": "摘要不符",
            "unexpected": "未声明",
        }
        rows = [
            {
                "文件": r["id"],
                "问题": translations[r["reason"]],
                "引用来源": "、".join(r["parents"]) or "入口或未声明",
            }
            for r in check["issues"]
        ]
        if len(rows) == 1:
            title = f"已拦截 · {rows[0]['文件']} {rows[0]['问题']}"
    elif data["reopened"]:
        title = ("标签已另存" if mode == EDIT else "工程已打包") + " · 八机位复开一致"
        scene = json.loads((ctx.out / "scene.json").read_bytes())
        info.append(
            "在 Blender 选择静态相机后跳至对应帧。另机复验时请单独携带 receipt.json。"
        )
        rows = [
            {
                "相机": r["name"],
                "对应帧": r["frame"],
                "焦距 mm": round(r["lens"], 3),
                "标签": scene["label"],
            }
            for r in scene["cameras"]
        ]
    else:
        title = (
            f"已找回 {len(check['restored'])} 件 · 另存副本"
            if mode == REPAIR
            else f"交接清单一致 · {len(check['verified'])} 件"
        )
        info.append("本次仅核对文件摘要，未启动 Blender。")
        rows = [
            {"找回文件": r["id"], "备份来源": r["source"]} for r in check["restored"]
        ] or [{"文件": name, "摘要": "一致"} for name in check["verified"]]
    return result(title, rows, info, **data)
