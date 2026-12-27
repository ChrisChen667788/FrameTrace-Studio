"""Installed Python distributions and the separately supplied release archive."""

import hashlib, zipfile, io, re
from importlib.metadata import distributions
from ..production import spec, text, upload, need, result, dump
from .v500 import code
from .v518 import scan

SPEC = spec(
    "发行文件与依赖物料清单",
    "静态扫描源代码 ZIP 与许可文件，另列本机 Python 环境的包名、版本与声明许可。二者独立计数。",
    upload("archive", "待检查发行目录 ZIP", ".zip"),
    text("owner", "撤回负责人代号", "LOCAL"),
)


def run(ctx, d):
    b = d["archive"]
    owner = code(d["owner"])
    issues = scan(b)
    components = []
    files = []
    for dist in distributions():
        meta = dist.metadata
        lic = meta.get("License-Expression") or meta.get("License") or ""
        components.append(
            dict(
                name=meta["Name"],
                version=dist.version,
                license=lic.strip()
                if len(lic) < 140 and "\n" not in lic and lic != "UNKNOWN"
                else None,
            )
        )
    components.sort(key=lambda x: (x["name"].casefold(), x["version"]))
    licenses = 0
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        for i, entry in enumerate(z.infolist(), 1):
            if entry.is_dir():
                continue
            need(not entry.flag_bits & 1, "不接受加密包")
            blob = z.read(entry)
            licensed = bool(
                re.fullmatch(
                    r"(?i)(license|licence|copying)(\.md|\.txt)?",
                    entry.filename.split("/")[-1],
                )
                and blob.strip()
            )
            if licensed:
                licenses += 1
            files.append(
                dict(
                    index=i,
                    path_hash=hashlib.sha256(entry.filename.encode()).hexdigest(),
                    sha=hashlib.sha256(blob).hexdigest(),
                    size=len(blob),
                    license_file=licensed,
                )
            )
    need(files, "空发行目录")
    unknown = sum(not x["license"] for x in components)
    dump(
        ctx,
        "inventory.json",
        dict(
            scope="installed-python-and-source-archive",
            owner=owner,
            archive=hashlib.sha256(b).hexdigest(),
            components=components,
            files=files,
            issues=issues,
        ),
    )
    return result(
        f"{len(files)} 个文件 · {len(components)} 个环境包 · {len(issues)} 项风险",
        issues[:100],
        [
            "缺少许可文件或许可待审，不能自动公开。"
            if not licenses or unknown
            else "声明许可与实际分发许可仍需人工审核。"
        ],
        unknown=unknown,
        licenses=licenses,
        risks=len(issues),
        published=False,
    )
