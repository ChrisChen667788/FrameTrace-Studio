from .n061 import *

SPEC = spec(
    "分批渲染与断点续算",
    "仅增量重算无损视频段。批次结束保留可复核缓存，可停止后继续。同名坏段强制重建。",
    num("limit", "本轮最多新算镜数", 8, 1, 24, step=1),
    toggle("cold", "忽略历史缓存"),
    kind="film",
)


def ff(*args):
    return checked(
        ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-y", *map(str, args)]
    )


def render(src, node, path, w):
    a = node["source"]
    n = node["frames"]
    fx = ["setpts=PTS-STARTPTS"]
    if node["brightness"]:
        fx.append(f"eq=brightness={node['brightness']}")
    if node["fadeIn"]:
        fx.append(f"fade=in:0:{node['fadeIn']}")
    if node["fadeOut"]:
        fx.append(f"fade=out:{n - node['fadeOut']}:{node['fadeOut']}")
    ff(
        "-ss",
        f"{a / 24:.9f}",
        "-i",
        src,
        "-vf",
        ",".join(fx),
        "-frames:v",
        n,
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        0,
        "-preset",
        "veryfast",
        "-threads",
        3,
        "-pix_fmt",
        "yuv420p",
        path,
    )
    verify(path, n, w)


def active_plan(ctx):
    r = latest(ctx, "n061")
    need(
        fingerprint(plan(ctx, r["plan"]["settings"])) == r["sha256"],
        "时间线、补录或解码工具有更新，请重算变更单",
    )
    return r["plan"]


def run(ctx, d):
    doc = active_plan(ctx)
    src = source(ctx)
    prev = (ctx.latest("n062") or {}).get("data", {})
    old = (
        prev.get("cache", {})
        if not d["cold"] and prev.get("engine") == doc["engine"]
        else {}
    )
    cache = {}
    count = 0
    cap = whole(d["limit"], 1, 24)
    warnings = []
    for node in doc["nodes"]:
        sig = node["signature"]
        name = sig + ".mp4"
        p = ctx.out / name
        if sig in cache:
            continue
        if sig in old:
            try:
                before = ctx.file("n062", name)
                need(digest(before) == old[sig], "坏段")
                shutil.copyfile(before, p)
                cache[sig] = old[sig]
                continue
            except (ValueError, OSError):
                warnings.append(f"{node['id']} 旧片段无效")
        if count >= cap:
            continue
        render(src, node, p, doc["width"])
        cache[sig] = digest(p)
        count += 1
    pending = [x["id"] for x in doc["nodes"] if x["signature"] not in cache]
    dump(ctx, "checkpoints.json", dict(cache=cache, pending=pending))
    return result(
        f"新算 {count} · 复用 {len(cache) - count} · 剩余 {len(pending)} 镜",
        warnings=warnings,
        cache=cache,
        pending=pending,
        plan=fingerprint(doc),
        engine=doc["engine"],
        until=doc["until"],
    )
