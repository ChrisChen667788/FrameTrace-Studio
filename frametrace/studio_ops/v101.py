from ..production import *
import subprocess, io, tempfile
from PIL import Image

SPEC = spec(
    "素材收件与指纹",
    "读取可信文件的实际特征。只存清单及摘要，不留原件。",
    upload(
        "source",
        "设计文件或媒体",
        ".png,.jpg,.jpeg,.webp,.mp4,.wav,.mp3,.blend,.glb,.step,.stp,.pdf,.md,.txt",
    ),
)


def examine(raw, filename):
    need(raw and len(raw) <= 40 * 1024**2, "选择不大于 40 MiB 的有效文件")
    ext = Path(filename).suffix.lower()
    info = {}
    if ext in (".jpg", ".jpeg", ".png", ".webp"):
        try:
            with Image.open(io.BytesIO(raw)) as im:
                need(
                    im.format
                    == {
                        ".jpg": "JPEG",
                        ".jpeg": "JPEG",
                        ".png": "PNG",
                        ".webp": "WEBP",
                    }[ext],
                    "图像类型不符",
                )
                info = {"宽": im.width, "高": im.height}
                im.verify()
        except Exception as e:
            raise ValueError("无法确认图片格式") from e
    elif ext in (".mp4", ".wav", ".mp3"):
        with tempfile.NamedTemporaryFile(suffix=ext) as f:
            f.write(raw)
            f.flush()
            p = subprocess.run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    "-protocol_whitelist",
                    "file",
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    f.name,
                ],
                timeout=15,
                capture_output=True,
            )
            need(p.returncode == 0, "不能解码媒体")
            m = json.loads(p.stdout)
            need(ext[1:] in m["format"]["format_name"].split(","), "文件容器与后缀不符")
            tracks = [s["codec_type"] for s in m["streams"]]
            need(("video" if ext == ".mp4" else "audio") in tracks, "缺少要求的轨道")
            info = {
                "轨道": ",".join(tracks),
                "秒": real(float(m["format"]["duration"]), 0.00001, 86400),
            }
    elif ext in (".md", ".txt"):
        info = {"字数": len(raw.decode("utf-8-sig"))}
    else:
        need(
            ext in (".blend", ".glb", ".stp", ".step", ".pdf")
            and raw.startswith(
                {".blend": b"BLENDER", ".glb": b"glTF", ".pdf": b"%PDF"}.get(
                    ext, b"ISO-10303-21"
                )
            ),
            "不支持此文件或头信息不符",
        )
        info = {"依据": "仅核对文件头，内部依赖待查"}
    return dict(
        name=Path(filename).name,
        sha256=hashlib.sha256(raw).hexdigest(),
        size=len(raw),
        features=info,
    )


def run(ctx, d):
    record = examine(d["source"], d["source_name"])
    dump(ctx, "intake.json", record)
    old = ctx.latest("v101")
    warnings = (
        ["同名文件内容已变化"]
        if old
        and old["data"]["name"] == record["name"]
        and record["sha256"] != old["data"]["sha256"]
        else []
    )
    return result(
        "已登记 " + record["name"],
        [
            {"属性": k, "值": v}
            for k, v in {**record["features"], "SHA-256": record["sha256"]}.items()
        ],
        warnings,
        **record,
    )
