"""Create a portable, human-readable project next to the reviewed files."""

import json
import shutil
import zipfile
from pathlib import Path

from . import cad, media
from .projects import check

SOURCE = Path(__file__).parent
SCRIPT = '''"""Run with Python 3.12 in the extracted folder. No network required at runtime."""
from pathlib import Path
import json,sys
from frametrace import BUILD_MODULE as engine

root=Path(__file__).resolve().parent
data=json.loads((root/"project.json").read_text(encoding="utf-8"))
out=root/"rebuilt"
if out.exists():
    raise SystemExit("rebuilt exists. Choose a fresh folder.")
if data["kind"]=="cad":
    print(engine.build(data["params"],out))
else:
    import hashlib, re
    assets=root/"assets"
    for s in data["shots"]:
        if "background" in s:
            raise SystemExit("Unexpected background path")
        name=s.get("asset", "")
        if name == "":
            continue
        if not isinstance(name, str) or not re.fullmatch(r"[a-f0-9]{64}[.](png|mp4)", name):
            raise SystemExit("Invalid asset name")
        path=assets/name
        if assets.is_symlink() or path.is_symlink() or not path.is_file() or path.resolve().parent!=assets:
            raise SystemExit("Invalid asset path")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest()!=name[:64]:
                raise SystemExit("Asset digest mismatch")
        s["background"]=str(path)
    if len(sys.argv)>1:
        data["shots"]=[s for s in data["shots"] if s["id"]==sys.argv[1]]
    print(engine.render(data,out,root/".cache"))
'''


def digest(path):
    with path.open("rb") as f:
        import hashlib

        return hashlib.file_digest(f, "sha256").hexdigest()


def compile_project(project, out, cache, assets):
    out.mkdir(parents=True)
    (out / "project.json").write_text(
        project.model_dump_json(indent=2), encoding="utf-8"
    )
    src = out / "frametrace"
    src.mkdir()
    (src / "__init__.py").touch()
    if project.kind == "cad":
        if project.reference:
            ref = assets / project.reference
            if not ref.is_file() or digest(ref) != project.reference[:64]:
                raise ValueError("原图代理丢失或有变动")
            (out / "source-review.json").write_text(
                json.dumps(
                    {
                        "proxy_sha256": project.reference[:64],
                        "warnings": check(project),
                        "source_included": False,
                        "approved": False,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        report = cad.build(project.params, out)
        files = ["cad", "cad_drawing", "cad_kernel"]
        if (SOURCE / "studio.py").exists():
            files.append("studio")
        deps = "cadquery-ocp-novtk==8.0.1.2.0"
    else:
        data = project.model_dump()
        files = ["media"]
        deps = "Pillow==12.3.0"
        lines = [
            "# " + project.title,
            "",
            "仅供审阅。原文摘录和推导需由负责人确认。",
            "",
        ]
        for s in data["shots"]:
            if s["asset"]:
                asset = assets / s["asset"]
                if not asset.is_file() or digest(asset) != s["asset"].split(".")[0]:
                    raise ValueError("引用素材缺失或已改变")
                (out / "assets").mkdir(exist_ok=True)
                shutil.copyfile(asset, out / "assets" / asset.name)
                s["background"] = str(out / "assets" / asset.name)
            lines.extend(
                [
                    f"## {s['id']} · {s['title']}",
                    "",
                    f"> {s['source']} ｜ {s['quote']}",
                    "",
                    s["text"],
                    "",
                    f"送读 · {s['narration']}",
                    f"字幕 · {s['caption'] or s['narration']}",
                    f"场记 · {s['note'] or '—'}",
                    "",
                ]
            )
        warnings = check(project)
        (out / "script.md").write_text("\n".join(lines + warnings), encoding="utf-8")
        report = media.render(data, out, cache)
        report["source_warnings"] = warnings
        if warnings:
            report["decision"] = "review"
        (out / "quality.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    for f in files:
        shutil.copyfile(SOURCE / (f + ".py"), src / (f + ".py"))
    (out / "requirements.txt").write_text(deps + "\n")
    (out / "rebuild.py").write_text(SCRIPT.replace("BUILD_MODULE", files[0]))
    (out / "README.txt").write_text(
        "镜证 · 本地审阅工程\n使用 Python 3.12，安装 requirements.txt 后执行 python rebuild.py。\n"
        "视频需 FFmpeg / ffprobe、中文字体，macOS Tingting 语音可选。单镜示例 python rebuild.py S01。\n"
        "每次复建请使用新的解压目录。项目数据在 project.json，各镜共用一个渲染器。\n"
        "跨机器语音、字体与版本将影响结果。复建仅重做几何或媒体，原文检查在工作台进行。\n"
        "标注点和代理图指纹随工程保留，对照用的原图代理不外带。\n工程可能含摘录、送读稿、嵌入素材及技术参数。仅供复核，未批准发布或生产。\n",
        encoding="utf-8",
    )
    # Volume metadata must not change the delivered manifest or expose Finder data.
    paths = [
        p for p in out.rglob("*")
        if p.is_file() and p.name != ".DS_Store" and not p.name.startswith("._")
    ]
    index = out / "sha256.json"
    index.write_text(
        json.dumps({str(p.relative_to(out)): digest(p) for p in paths}, indent=2)
    )
    with zipfile.ZipFile(
        out / "bundle.zip", "w", compression=zipfile.ZIP_DEFLATED
    ) as z:
        for path in paths + [index]:
            z.write(path, str(path.relative_to(out)))
    return report
