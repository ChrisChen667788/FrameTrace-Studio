from .v200 import form, field, need, label
import hashlib, zipfile, json, io
from PIL import Image

SPEC = form(
    "交付包逐项签核",
    "将本修订的像素清样与简化外形按接收对象打包。接收人代号只留在本机。手工复核不得替代企业签发。",
    field("receiver", "接收对象代号", "text", ""),
    field("checker", "独立复核人代号", "text", ""),
    field(
        "picture",
        "已审 PNG 完整摘要",
        "text",
        "",
        from_op="v217",
        from_key="data.sha256",
    ),
    field(
        "shape",
        "已审 STEP 完整摘要",
        "text",
        "",
        from_op="v218",
        from_key="data.sha256",
    ),
    field("consent", "已对照前序清样并核对这次接收范围", "bool", False),
)


def run(ctx, d):
    receiver = label(d["receiver"])
    checker = label(d["checker"])
    need(d["consent"] is True and receiver != checker, "请核实独立复核人与授权范围")
    tree = ctx.latest("v209")
    packet = {}
    digests = {}
    need(tree, "本版缺少装配树")
    for key, op, name in [
        ("picture", "v217", "redacted.png"),
        ("shape", "v218", "envelope.step"),
    ]:
        item = ctx.latest(op)
        need(item, "需先完成脱敏图和外部结构简化")
        if key == "shape":
            need(
                item["data"]["assembly"] == tree["data"]["sha256"],
                "装配树已改变，请重新核对外形",
            )
        b = ctx.file(op, name).read_bytes()
        dig = hashlib.sha256(b).hexdigest()
        need(dig == item["data"]["sha256"] == d[key], "候选已变更或未核对本次摘要")
        if key == "picture":
            with Image.open(io.BytesIO(b)) as im:
                need(
                    im.format == "PNG" and im.mode == "RGB" and not im.info,
                    "清样像素格式不符",
                )
                im.verify()
        packet[name] = b
        digests[name] = dig
    packet["receipt.json"] = json.dumps(
        dict(
            files=digests,
            scope="appearance only",
            manufacturing_approved=False,
            customer_signed=False,
        ),
        indent=2,
    ).encode()
    path = ctx.out / "appearance.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for k, b in packet.items():
            z.writestr(k, b)
    with zipfile.ZipFile(path) as z:
        need(z.testzip() is None and set(z.namelist()) == set(packet), "清单读回异常")
    return dict(
        summary="外观候选 · 仅含 PNG、STEP 和文件回执",
        rows=[
            {"文件": k, "字节": len(v), "摘要": hashlib.sha256(v).hexdigest()[:16]}
            for k, v in packet.items()
        ],
        data=dict(sha256=hashlib.sha256(path.read_bytes()).hexdigest(), signed=False),
        warnings=["本机复核记录。未向外部发送文件，不构成签章或制造放行。"],
    )
