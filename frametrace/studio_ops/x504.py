"""Anonymize comparable stills and audio for manual scoring; strip file metadata."""

from ..production import (
    spec,
    text,
    grid,
    need,
    seq,
    expect,
    result,
    dump,
    upload,
    option,
    toggle,
    fingerprint,
    compact,
)
from .v500 import positive, code
from .v512 import decode
from PIL import Image, ImageOps
import io, hashlib, secrets, wave, zipfile

SPEC = spec(
    "同题美术与旁白盲评制包",
    "任选两至四个渠道，按文件顺序填授权和成本。评审仅接收 blind.zip。审计映射保留给制片。",
    option("kind", "评审环节", "静帧", "配音"),
    text("brief", "同题简报或旁白原文"),
    *[
        upload(
            k, "样本 " + k.upper(), ".png,.jpg,.webp,.wav,.m4a,.ogg,.webm", k in "ab"
        )
        for k in "abcd"
    ],
    toggle("consent", "已获同题内部盲评和导出授权"),
    grid(
        "sources",
        "渠道、版本、许可、累计成本分、尝试数、可用数、人工分钟",
        [
            dict(
                provider=name,
                version="",
                license="",
                cents=0,
                attempts=1,
                usable=1,
                minutes=0,
            )
            for name in ("GPT Image", "MiniMax")
        ],
    ),
)


def run(ctx, d):
    brief = expect(d["brief"], 2000)
    keys = [k for k in "abcd" if d.get(k)]
    need(
        d["consent"] is True
        and len(keys) == len(seq(d["sources"], 4))
        and len(keys) >= 2,
        "授权、样本与渠道数量需一致",
    )
    seen = set()
    samples = []
    shape = None
    for k, r in zip(keys, d["sources"]):
        src = dict(
            provider=expect(r["provider"]),
            version=expect(r["version"]),
            license=code(r["license"]),
            cents=positive(r["cents"], lo=0),
            minutes=positive(r["minutes"], lo=0),
            attempts=positive(r["attempts"]),
            usable=positive(r["usable"], r["attempts"]),
        )
        content = d[k]
        buf = io.BytesIO()
        if d["kind"] == "静帧":
            with Image.open(
                io.BytesIO(content), formats=["PNG", "JPEG", "WEBP"]
            ) as image:
                need(
                    image.width * image.height <= 12_000_000 and not image.is_animated,
                    "请使用 1200 万像素内的静帧",
                )
                im = ImageOps.exif_transpose(image).convert("RGB")
                shape = shape or im.size
                need(shape == im.size, "请统一画布尺寸")
                Image.frombytes("RGB", shape, im.tobytes()).save(buf, "PNG")
            ext = "png"
        else:
            pcm, peak = decode(content, ctx.out)
            src["peak"] = peak
            with wave.open(buf, "wb") as w:
                w.setparams((1, 2, 48000, len(pcm) // 2, "NONE", "NONE"))
                w.writeframes(pcm)
            ext = "wav"
        body = buf.getvalue()
        h = hashlib.sha256(body).hexdigest()
        need(h not in seen, "重复样本")
        seen.add(h)
        src.update(hash=h, original=hashlib.sha256(content).hexdigest())
        samples.append((body, src))
    secrets.SystemRandom().shuffle(samples)
    ids = {str(i + 1): s[1] for i, s in enumerate(samples)}
    public = {i: r["hash"] for i, r in ids.items()}
    lock = fingerprint([brief, d["kind"], public])
    with zipfile.ZipFile(ctx.out / "blind.zip", "w") as z:
        for i, (b, r) in enumerate(samples, 1):
            z.writestr(f"{i}.{ext}", b)
        z.writestr("brief.json", compact(dict(brief=brief, hashes=public, lock=lock)))
    dump(ctx, "producer.json", dict(lock=lock, sources=ids))
    return result(
        f"{len(ids)} 份样本 · 请仅分发 blind.zip",
        [dict(编号=i, 摘要=r["hash"][:16]) for i, r in ids.items()],
        ["编号打乱并去除文件元数据，画面水印或说话人身份仍可能被识别。"],
        lock=lock,
        sources=ids,
        kind=d["kind"],
    )
