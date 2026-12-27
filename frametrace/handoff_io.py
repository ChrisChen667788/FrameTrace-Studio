"""Read bounded, data-only deliveries. No zip members are executed or extracted."""

import hashlib
import io
import json
import re
import stat
import subprocess
import tempfile
import zipfile
import zlib
from pathlib import Path

from PIL import Image
from .projects import Project

UPPER = 40 * 1024**2


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_upload(upload):
    data = upload.file.read(UPPER + 1)
    if not data or len(data) > UPPER:
        raise ValueError("来件须为 1 B 至 40 MiB")
    return data


def proxy(data):
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as im:
            if im.width * im.height > 32_000_000:
                raise ValueError()
            im.thumbnail((2560, 2560))
            rgb = im.convert("RGB")
            rgb.info.clear()
            out = io.BytesIO()
            rgb.save(out, "PNG")
            return out.getvalue()
    except Exception as exc:
        raise ValueError("无法解读图像，请用上传原图时的清晰版本") from exc


def inspect_movie(data):
    if data[4:8] != b"ftyp":
        raise ValueError("请选择含视频轨的 MP4")
    try:
        with tempfile.TemporaryDirectory() as td:
            file = Path(td) / "incoming.mp4"
            file.write_bytes(data)
            result = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-f",
                    "mov",
                    "-select_streams",
                    "v:0",
                    "-show_entries",
                    "stream=width,height,codec_name:format=duration",
                    "-of",
                    "json",
                    str(file),
                ],
                check=True,
                capture_output=True,
                timeout=12,
            )
            fields = json.loads(result.stdout)
            video = fields["streams"][0]
            duration = float(fields["format"]["duration"])
            if (
                not 0 < duration < 86400
                or not 0 < video["width"] * video["height"] <= 32_000_000
            ):
                raise ValueError()
            return {
                "width": video["width"],
                "height": video["height"],
                "seconds": round(duration, 3),
                "codec": video["codec_name"],
            }
    except Exception as exc:
        raise ValueError("未找到可用视频轨，请检查 ffprobe 和来件格式") from exc


def checked_json(data):
    def unique(pairs):
        d = dict(pairs)
        if len(d) != len(pairs):
            raise ValueError("清单或工程数据出现重复字段")
        return d

    try:
        return json.loads(data, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("工程数据或校验清单无法读取") from exc


def check_names(entries):
    if len(entries) > 256 or sum(i.file_size for i in entries) > 160 * 1024**2:
        raise ValueError("超出单批 256 件或展开后 160 MiB 的限制")
    seen = set()
    for info in entries:
        name = info.filename
        if (
            not re.fullmatch(
                r"[A-Za-z0-9_][\w.-]*(?:/[A-Za-z0-9_][\w.-]*){0,4}", name, re.ASCII
            )
            or info.orig_filename != name
            or len(name) > 192
            or name.casefold() in seen
            or info.flag_bits & 1
            or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
            or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
        ):
            raise ValueError("来件有重复、特殊、加密或不受支持的路径")
        seen.add(name.casefold())


def inspect_zip(data):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            check_names(entries)
            if not {"sha256.json", "project.json"} <= set(archive.namelist()):
                raise ValueError("需要镜证完整工程包，未找到工程或文件清单")
            if (
                archive.getinfo("sha256.json").file_size > 256 * 1024
                or archive.getinfo("project.json").file_size > 1024 * 1024
            ):
                raise ValueError("工程描述超过接收范围")
            manifest = checked_json(archive.read("sha256.json"))
            if not isinstance(manifest, dict) or set(manifest) != set(
                archive.namelist()
            ) - {"sha256.json"}:
                raise ValueError("清单与实际文件不符，存在额外文件或缺件")
            for key, expected in manifest.items():
                with archive.open(key) as stream:
                    if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
                        raise ValueError(f"{key} 摘要不匹配")
            project = Project.model_validate(checked_json(archive.read("project.json")))
            # Only declared, hash-addressed media are copied into the new workspace.
            assets = {}
            for shot in project.shots:
                if not shot.asset or shot.asset in assets:
                    continue
                name = "assets/" + shot.asset
                if manifest.get(name) != shot.asset[:64]:
                    raise ValueError(f"{shot.id} 引用的素材缺失或已替换")
                content = archive.read(name)
                if shot.asset.endswith(".png"):
                    if not content.startswith(b"\x89PNG\r\n\x1a\n"):
                        raise ValueError("插图格式不符")
                    proxy(content)
                else:
                    inspect_movie(content)
                assets[shot.asset] = content
            return project, assets, sorted(manifest)
    except (
        zipfile.BadZipFile,
        RuntimeError,
        EOFError,
        OSError,
        zlib.error,
        NotImplementedError,
        OverflowError,
    ) as exc:
        raise ValueError("工程压缩包损坏或不兼容") from exc


def inspect_file(data, suffix):
    info = {"sha256": sha(data), "size": len(data)}
    if suffix == ".md":
        try:
            draft = data.decode("utf-8-sig").strip()
        except UnicodeError as exc:
            raise ValueError("请提供 UTF-8 讲稿") from exc
        if not draft or "\x00" in draft:
            raise ValueError("未找到可读讲稿")
        return dict(info, kind="script", preview=draft[:360], characters=len(draft))
    if suffix == ".mp4":
        return dict(info, kind="movie", **inspect_movie(data))
    if suffix != ".zip":
        raise ValueError("接收镜证 ZIP、MP4 或 Markdown 讲稿")
    project, assets, files = inspect_zip(data)
    return dict(
        info,
        kind="bundle",
        title=project.title,
        project=project.kind,
        items=files,
        missing_reference=bool(project.reference),
        assets=len(assets),
    )
