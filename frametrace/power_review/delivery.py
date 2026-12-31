"""Pixel comparisons and rights-scoped offline teaching bundles."""

import html
import io
import json
import re
import zipfile
from datetime import date

from PIL import ImageChops, ImageDraw

from ..advisor import cases_power as legacy
from ..advisor.cases_core import (
    codes,
    digest,
    enum,
    integer,
    items,
    need,
    rows,
    sha,
    text,
    token,
)
from .common import artifact, binary, fields, pcm, pixels, png, sha256
from .energy import balance


def compare(d):
    fields(
        d,
        "source patch edits fps transform codec",
        "cold rebuild audio captions first_frame",
    )
    need(("cold" in d) != ("rebuild" in d), "请提供独立冷建帧或可回放的重建操作")
    source = items(d["source"], 120)
    patch = items(d["patch"], 120)
    count = len(source)
    start = integer(d.get("first_frame", 0))
    need(len(patch) == count, "源片与修改片帧数不一致")
    codec = enum(d["codec"], ("lossless", "lossy"))
    from ..advisor.cases_core import ratio

    fps = ratio(d["fps"])
    need(1 <= fps <= 240, "帧率不支持")
    tr = fields(d["transform"], "input output intent")
    for k in ("input", "output"):
        enum(tr[k], ["sRGB", "Rec.709", "Display-P3"])
    text(tr["intent"], 128)
    cold = items(d["cold"], 120) if "cold" in d else None
    if cold:
        need(len(cold) == count, "冷建帧数不一致")
    commands = {}
    if cold is None:
        for op in items(d["rebuild"], 120):
            fields(op, "frame rect rgb")
            i = integer(op["frame"], 0, count - 1)
            commands.setdefault(i, []).append(op)
    digests = {"source": [], "patch": [], "cold": []}
    size = None
    files = []
    plots = []
    errors = {}
    for i in range(count):
        orig = pixels(binary(source[i]), size)
        size = orig.size
        need(size[0] * size[1] * count <= 36_000_000, "请拆成较小的复验窗口")
        edit = pixels(binary(patch[i]), size)
        rebuilt = pixels(binary(cold[i]), size) if cold else orig.copy()
        for op in commands.get(i, []):
            a, b, c, e = map(integer, items(op["rect"], 4))
            need(a < c <= size[0] and b < e <= size[1], "局部重建区域无效")
            color = tuple(integer(v, 0, 255) for v in items(op["rgb"], 3))
            need(len(color) == 3, "请给出 RGB 三色")
            ImageDraw.Draw(rebuilt).rectangle([a, b, c - 1, e - 1], color)
        for k, im in zip(digests, (orig, edit, rebuilt), strict=True):
            digests[k].append(sha256(im.tobytes()))
        delta = ImageChops.difference(orig, edit)
        mismatch = ImageChops.difference(edit, rebuilt)
        if mismatch.getbbox() and len(errors) < 3:
            mismatch.thumbnail((640, 360))
            errors[i] = mismatch
        row = {
            "frame": start + i,
            "time_s": str((start + i) / fps),
            "changed_bbox": delta.getbbox(),
            "mismatch_bbox": mismatch.getbbox(),
            "max_channel_delta": max(mx for _, mx in delta.getextrema()),
        }
        plots.append(row)
    report = legacy.compare({**digests, "first_frame": start, "edits": d["edits"]})
    # Produce actual RGB difference maps for the first failing frames before
    # exporting a successful demonstration, with a bounded artifact budget.
    faulty = set().union(*report["examples"].values())
    indexes = sorted(range(count), key=lambda i: (start + i not in faulty, i))
    for i in indexes:
        if plots[i]["changed_bbox"] is None and plots[i]["mismatch_bbox"] is None:
            continue
        edit = pixels(binary(patch[i]), size)
        diff = errors.get(i) or ImageChops.difference(
            pixels(binary(source[i]), size), edit
        )
        diff.thumbnail((640, 360))
        name = f"diff-{start + i}.png"
        plots[i]["preview"] = name
        plots[i]["reference"] = "cold" if i in errors else "source"
        files.append(artifact(name, "image/png", png(diff)))
        if len(files) == 3:
            break
    issues = []
    for key, n in report["counts"].items():
        if n:
            issues.append(
                {
                    "outside": "锁定区出现像素差异",
                    "missed": "预期更新区未改变",
                    "cold": "与冷建结果不一致",
                }[key]
            )
    for name in ("audio", "captions"):
        if name not in d:
            continue
        val = fields(d[name], "incremental cold")
        if name == "audio":
            left, right = pcm(val["incremental"]), pcm(val["cold"])
        else:
            left, right = [items(val[k]) for k in ("incremental", "cold")]
            for track in (left, right):
                last = 0
                for cue in track:
                    fields(cue, "start end text")
                    a, b = integer(cue["start"]), integer(cue["end"])
                    need(last <= a < b <= count, "字幕窗口错误")
                    text(cue["text"])
                    last = b
        if left != right:
            issues.append(
                "冷建样点或采样率不同" if name == "audio" else "冷建字幕或时码不同"
            )
    if codec == "lossy" or tr["input"] != tr["output"]:
        issues.append("有损编码或色彩空间变换，须人工审片")
    report.update(
        state="blocked" if not report["ok"] else "review",
        ok=not issues,
        issues=issues,
        transform=tr,
        size=list(size),
        frames=plots,
        artifacts=files,
        checked_layers=["pixels", *[k for k in ("audio", "captions") if k in d]],
    )
    if any("冷建" in x for x in issues):
        report["state"] = "blocked"
    return report


def _json(value):
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    ).encode()


def _archive(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, body in sorted(entries.items()):
            z.writestr(zipfile.ZipInfo(name), body, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _player(title, chapters):
    page = [
        '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; media-src 'self' file:">""",
        "<style>body{font:16px/1.65 system-ui;background:#112534;color:#ebf5f7;margin:5% auto;max-width:760px;padding:0 16px}a{color:#9be5dc}article{padding:18px;border:1px solid #577077;margin:12px 0}audio{width:100%}</style>",
        "<title>" + html.escape(title) + "</title><h1>" + html.escape(title) + "</h1>",
    ]
    page.extend(f'<a href="#c{i}">第 {i} 章</a>　' for i in range(1, len(chapters) + 1))
    for i, c in enumerate(chapters, 1):
        page.append(
            f'<article id="c{i}"><h2>{html.escape(c["title"])}</h2><p>{html.escape(c["formula"])}</p><p>{html.escape(c["script"])}</p><small>{html.escape(c["source"])}</small>'
        )
        if c["audio"]:
            page.append(f'<audio controls src="{c["audio"]}"></audio>')
        else:
            page.append("<p>本章待录音，仅供校稿。</p>")
        target = c["return_to"]
        if target:
            page.append(f'<a href="#c{target}">返回第 {target} 章</a>')
        page.append("</article>")
    return "".join(page).encode()


_SCRIPT = b"""import json, pathlib
from decimal import Decimal
for item in json.loads(pathlib.Path(__file__).with_name("rules.json").read_bytes()):
    net=Decimal(item["net"])
    quantities=[Decimal(row["filled"]) for row in item["orders"]]
    if net-sum(quantities)!=Decimal(item["exposure"]):raise ValueError("check failed")
    print(item["exposure"],"MWh")
"""


def _course(d):
    fields(d, "mode site title use as_of chapters", "archive")
    site = token(d["site"])
    scope = token(d["use"])
    title = text(d["title"])
    day = date.fromisoformat(text(d["as_of"], 10))
    entries = {}
    chapters = []
    rules = []
    rights = []
    master = {k: "" for k in ("site", "title", "as_of")}
    master.update(use="", mode="build", chapters=[])
    unresolved = []
    for n, (key, c) in enumerate(rows(items(d["chapters"], 30)).items(), 1):
        fields(c, "id title sheet source grant", "voice return_to")
        grant = fields(c["grant"], "id site scopes until revoked")
        need(
            grant["revoked"] is False
            and date.fromisoformat(text(grant["until"], 10)) >= day
            and token(grant["site"]) == site
            and scope in codes(grant["scopes"]),
            "授权已失效、跨主体或用途不符",
        )
        token(grant["id"])
        calculation = balance(c["sheet"])
        need(calculation["site"] == site, "电量表主体不一致")
        statement = calculation["spoken"]
        source = text(c["source"])
        rules.append(calculation)
        rights.append(grant)
        ret = c.get("return_to")
        if ret is not None:
            integer(ret, 1, n - 1)
        audio = None
        if "voice" in c:
            voice = fields(c["voice"], "wave grant statement_sha256")
            need(
                token(voice["grant"]) == grant["id"]
                and sha(voice["statement_sha256"]) == digest(statement),
                "录音与授权或讲稿不匹配",
            )
            raw, _ = pcm(voice["wave"])
            need(any(raw), "静音不作为课件旁白")
            audio = f"voice/{n}.wav"
            entries[audio] = binary(voice["wave"])
        else:
            unresolved.append(key)
        chapters.append(
            {
                "id": key,
                "title": text(c["title"]),
                "script": statement,
                "formula": calculation["formula"],
                "source": source,
                "audio": audio,
                "return_to": ret,
            }
        )
        # Import only structural choices. Never project editable strings into
        # the reusable template, including titles, numbers or license names.
        master["chapters"].append(
            {
                "id": f"chapter-{n}",
                "title": "",
                "source": "",
                "sheet": {},
                "grant": {},
                **({"return_to": ret} if ret else {}),
            }
        )
    entries.update(
        {
            "index.html": _player(title, chapters),
            "script.json": _json(chapters),
            "rights.json": _json(rights),
            "rules.json": _json(rules),
            "recalculate.py": _SCRIPT,
        }
    )
    manifest = {
        "site": site,
        "title": title,
        "use": scope,
        "as_of": day.isoformat(),
        "members": {k: sha256(v) for k, v in entries.items()},
    }
    entries["manifest.json"] = _json(manifest)
    issue = ["存在未录音章节，尚不能交片"] if unresolved else []
    result = {
        "course": manifest,
        "missing_voice": unresolved,
        "issues": issue,
        "state": "draft" if unresolved else "review",
        "artifacts": [artifact("template.json", "application/json", _json(master))],
    }
    if d["mode"] == "build":
        need("archive" not in d, "导出时不得混入旧交接包")
        result["artifacts"].append(
            artifact("course.zip", "application/zip", _archive(entries))
        )
        return result
    raw = binary(d["archive"], 4_000_000)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = z.namelist()
        need(
            set(names) == set(entries) and len(names) == len(entries),
            "缺失、越界、重复或多余文件",
        )
        for i in z.infolist():
            expected = entries[i.filename]
            need(
                i.file_size == len(expected)
                and i.compress_type in (0, 8)
                and not (i.flag_bits & 1)
                and (i.external_attr >> 16) & 0o170000 in (0, 0o100000),
                "文件格式或尺寸异常",
            )
            need(z.read(i) == expected, "交接包与原始课程不符")
    result["verified_members"] = len(entries)
    return result


def handoff(d):
    mode = enum(d["mode"], ("build", "verify", "manifest"))
    if mode == "manifest":
        fields(d, "mode expected actual title player_title use licensed")
        for group in ("expected", "actual"):
            for file in items(d[group]):
                path = text(file["path"])
                need(
                    not re.search(r"[:\\]", path)
                    and not path.endswith(".")
                    and all(not part.endswith(".") for part in path.split("/")),
                    "越界文件名",
                )
        report = legacy.handoff(d)
        return {
            **report,
            "state": "review" if report["ok"] else "blocked",
            "issues": [k for k, v in report.items() if v and k != "ok"],
        }
    return _course(d)
