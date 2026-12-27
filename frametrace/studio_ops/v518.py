from ..production import *
import zipfile, io

SPEC = spec(
    "发行隐私检查",
    "本地静态检查归档。仅读取文本和路径，提示私有内容类别，嵌套压缩包和二进制需单独确认。",
    upload("archive", "ZIP 文件", ".zip"),
)


def scan(raw):
    need(zipfile.is_zipfile(io.BytesIO(raw)), "无法识别 ZIP")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        entries = z.infolist()
        need(
            0 < len(entries) <= 3000
            and sum(f.file_size for f in entries) <= 150 * 1024**2,
            "文件过多或解压总量超限",
        )
        out = []
        seen = set()
        for i, f in enumerate(entries, 1):
            name = f.filename.replace("\\", "/")
            parts = name.lower().split("/")
            ext = Path(name).suffix.lower()
            why = []
            if (
                name.startswith("/")
                or ".." in parts
                or ":" in name
                or f.flag_bits & 1
                or (f.external_attr >> 16) & 0o170000 == 0o120000
            ):
                why.append("路径或权限异常")
            if name.casefold() in seen:
                why.append("名称冲突")
            seen.add(name.casefold())
            if (
                set(parts) & {".git", "state", "workspace", "state-v6", ".ssh"}
                or parts[-1].startswith(".env")
                or ext in [".db", ".sqlite", ".pem", ".key"]
            ):
                why.append("本机状态或受限配置")
            if ext in [".zip", ".tgz", ".rar", ".7z", ".tar", ".gz"]:
                why.append("嵌套归档待单查")
            if (
                (
                    ext
                    in [
                        ".md",
                        ".txt",
                        ".json",
                        ".yaml",
                        ".lock",
                        ".command",
                        ".svg",
                        ".py",
                        ".toml",
                        ".ts",
                        ".tsx",
                        ".log",
                        ".csv",
                        ".html",
                        ".xml",
                        ".css",
                        ".js",
                    ]
                    or parts[-1] == ".gitignore"
                )
                and not why
                and not f.is_dir()
            ):
                if f.file_size > 3 * 1024**2:
                    why.append("大文件待查")
                else:
                    doc = z.read(f)
                    if ext == ".svg":
                        from ..cad import read_drawing

                        try:
                            read_drawing(doc)
                        except ValueError:
                            why.append("非受控参数图")
                    if ext == ".command" and hashlib.sha256(doc).hexdigest() not in {
                        "2ad96db1e6bb60014b1836bb3e9fe1325a10ddfd5862cbd56824dcaaf22f511c",
                        "466ce008ae98abf7f95deb985026fce09519724ed3207e8f277c2f5e55b1e856",
                        "513a36368ee7cd6caeab9e2ce276ab4590b3edcc10fab0228af1651050b43bb8",
                    }:
                        why.append("未审启动器")
                    if ext == ".lock":
                        import tomllib

                        try:
                            packages = tomllib.loads(doc.decode())["package"]
                            need(0 < len(packages) <= 500, "依赖数量异常")
                            for package in packages:
                                need(
                                    package.get("version")
                                    and package["source"]
                                    in (
                                        {"registry": "https://pypi.org/simple"},
                                        {"virtual": "."},
                                        {"editable": "."},
                                    ),
                                    "未审依赖源",
                                )
                                for file in package.get("wheels", []) + (
                                    [package["sdist"]] if "sdist" in package else []
                                ):
                                    need(
                                        file["url"].startswith(
                                            "https://files.pythonhosted.org/"
                                        )
                                        and re.fullmatch(
                                            r"sha256:[0-9a-f]{64}", file["hash"]
                                        ),
                                        "缺失依赖指纹",
                                    )
                        except (ValueError, KeyError, TypeError, AttributeError):
                            why.append("锁文件来源未核")
                    if re.search(
                        rb"/(?:Users|home|Volumes)/[^/ \n]+/|[A-Za-z]:\\Users\\", doc
                    ):
                        why.append("绝对私有路径")
                    if re.search(
                        rb'(?i)(?:api[_-]?key|password|token)\s*[:=]\s*["\x27][a-z0-9_\-]{16,}["\x27]',
                        doc,
                    ):
                        why.append("疑似凭据")
            elif not why and not f.is_dir():
                why.append("未检查二进制或未知格式")
            if why:
                out.append(
                    {
                        "归档序号": i,
                        "类型": ext if re.fullmatch(r"\.[a-z0-9]{1,9}", ext) else "—",
                        "需复查": "、".join(why),
                    }
                )
    return out


def run(ctx, d):
    issues = scan(d["archive"])
    dump(ctx, "privacy.json", issues)
    return result(
        f"{len(issues)} 项待查",
        issues[:200],
        ["扫描结果不可替代人工审查。"],
        count=len(issues),
    )
