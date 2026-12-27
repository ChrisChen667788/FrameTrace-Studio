from .n070 import *

SPEC = spec(
    "按角色分发课程",
    "由主附片播放器生成角色独立的 ZIP。学员仅含练习卷。讲师附题解和讲稿，制作交接附已验证原版工程。",
    option("role", "接收人", "学员", "讲师", "制作交接"),
    grid("questions", "题号、镜号、题干、题解", defaults(v417.SPEC)["questions"]),
    toggle("confirmed", "已核对输出范围与内部授权"),
    kind="film",
)


def sheets(ctx, questions, role):
    need(role in ("学员", "讲师", "制作交接"), "未知角色")
    with tempfile.TemporaryDirectory(dir=ctx.out) as t:
        child = copy.copy(ctx)
        child.out = Path(t)
        v417.run(child, dict(questions=questions))
        rows = json.loads((child.out / "quiz.json").read_bytes())
    return {"practice.html": v417.render(rows, False)} | (
        {"answers.html": v417.render(rows, True), "quiz.json": compact(rows)}
        if role != "学员"
        else {}
    )


def run(ctx, d):
    need(d["confirmed"] is True, "需核对范围和授权")
    player = latest(ctx, "n070")
    doc = lesson(ctx)
    need(player["source"] == fingerprint(doc), "播放器已过期")
    role = d["role"]
    s = sheets(ctx, d["questions"], role)
    files = {"player.zip": ctx.file("n070", "player.zip")}
    if role != "学员":
        files["script.md"] = source(ctx, "script.md")
    if role == "制作交接":
        from .n049 import environment
        from .v302 import checked
        import platform

        s["runtime.json"] = compact(
            dict(
                layout=environment(),
                python=platform.python_version(),
                tools={
                    k: checked([k, "-version"]).decode().splitlines()[0]
                    for k in ("ffmpeg", "ffprobe")
                },
                missing=["系统字体须在目标机自行核验许可和安装", "需匹配本地语音引擎"],
            )
        )
        files["source.zip"] = v418.original(ctx)
    hashes = {k: digest(p) for k, p in files.items()} | {
        k: hashlib.sha256(v.encode()).hexdigest() for k, v in s.items()
    }
    manifest = dict(
        role=role,
        revision=ctx.v,
        files=hashes,
        missing=[] if player["insert"] else ["extra.mp4"],
        main=doc["main"],
    )
    path = ctx.out / "course.zip"
    with zipfile.ZipFile(path, "w") as z:
        for k, v in s.items():
            z.writestr(k, v)
        for k, p in files.items():
            z.write(p, k)
        z.writestr("manifest.json", compact(manifest))
    return result(
        role + " · " + str(len(hashes)) + " 项",
        [{"文件": k, "摘要": h[:12]} for k, h in hashes.items()],
        manifest=manifest,
        sha256=digest(path),
    )
