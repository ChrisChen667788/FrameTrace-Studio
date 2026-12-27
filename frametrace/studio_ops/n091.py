"""Single-window, revision and generation bound hint lease. No screen capture."""

from PIL import Image
import io
from ..production import (
    spec,
    option,
    text,
    num,
    toggle,
    grid,
    upload,
    need,
    seq,
    result,
)
from .v500 import transaction, now, code, positive

SPEC = spec(
    "窗口授权与脱敏预览",
    "先授权一个窗口，再按代次上传窗口 PNG，黑框遮挡敏感范围。收到失焦、切换或撤权即使旧代次失效。此工具不主动抓屏。",
    text("desk", "工作站代号", "D1"),
    text("window", "窗口代号", "W1"),
    option("event", "动作", "授权", "预览", "失焦", "关闭", "撤权", "切换"),
    num("revision", "预期代次", 0, 0, 10**9, step=1),
    toggle("consent", "已获该窗口本次展示许可"),
    upload("image", "可选窗口截图", ".png", False),
    grid("boxes", "遮挡矩形 [左,上,右,下]，右下不含", [[0, 0, 50, 25]]),
)


def run(ctx, d):
    desk = code(d["desk"])
    win = code(d["window"])
    event = d["event"]
    with transaction(ctx) as db:
        db.execute(
            "create table if not exists ft8_hint(desk text primary key,win text,pid text,rev int,epoch int,expires int)"
        )
        r = db.execute("select * from ft8_hint where desk=?", (desk,)).fetchone()
        epoch = r["epoch"] if r else 0
        expiry = 0
        if event in ("授权", "预览"):
            need(
                positive(d["revision"], lo=0) == epoch and d["consent"] is True,
                "代次失效或未经授权",
            )
            if event == "预览":
                need(
                    r
                    and r["win"] == win
                    and r["pid"] == ctx.pid
                    and r["rev"] == ctx.v
                    and r["expires"] > now()
                    and d.get("image"),
                    "需当前授权窗口及图像",
                )
                expiry = r["expires"]
                with Image.open(io.BytesIO(d["image"]), formats=["PNG"]) as im:
                    need(
                        im.width * im.height <= 10000000 and not im.is_animated,
                        "请使用单帧 PNG",
                    )
                    copy = im.convert("RGB")
                    copy.info.clear()
                    for box in seq(d["boxes"], 64):
                        need(
                            type(box) == list
                            and len(box) == 4
                            and all(type(x) == int for x in box)
                            and 0 <= box[0] < box[2] <= im.width
                            and 0 <= box[1] < box[3] <= im.height,
                            "遮挡框无效",
                        )
                        copy.paste((0, 0, 0), tuple(box))
                    need(expiry > now(), "处理时授权已过期")
                    copy.save(ctx.out / "redacted.png")
            else:
                expiry = now() + 60
        else:
            need(event in ("失焦", "关闭", "撤权", "切换"), "未知事件")
        if event != "预览":
            epoch += 1
            db.execute(
                "insert or replace into ft8_hint values(?,?,?,?,?,?)",
                (desk, win, ctx.pid, ctx.v, epoch, expiry),
            )
    return result(
        f"代次 {epoch} · " + ("本窗口可预览" if expiry else "授权已撤销"),
        warnings=["已保存的脱敏预览仍在本机历史中。截图来源和遮挡完整性须人工核对。"],
        epoch=epoch,
        until=expiry,
    )
