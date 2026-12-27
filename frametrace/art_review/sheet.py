"""One reproducible local handoff for manual generation. No credentials or egress."""

from .scene import PROVIDERS, Scene, compact, digest


def prepare(body):
    scene = Scene.parse(body)
    b = scene.brief
    text = "\n".join(
        (
            b["prompt"],
            f"机位与构图　{b['camera']}",
            f"技术约束　{b['constraints']}",
            f"交付规格　{b['width']} × {b['height']} px，单张静帧。",
        )
    )
    if b["referenceSha256"]:
        text += "\n以随附的同一张参考原图为准。"
    if b["protected"]:
        text += "\n以下区域按原图逐像素保留。以左上角为原点，右下界不计入。"
        text += "\n[左,上,右,下] " + compact(b["protected"])
    proof = digest(text.encode())
    lines = [
        "镜证 · 三家同题 / 本地工作单",
        "委托号　" + (b["task"] or "未填"),
        "场景摘要　" + scene.contract,
        "提示词摘要　" + proof,
        "参考图摘要　" + (b["referenceSha256"] or "无"),
        "仅供本地核对。工作单不含参考图、密钥、账号及模型回执。导出不会下单。",
        "请先确认每个渠道获准使用这些资料，确认其原生分辨率与参考输入能力。",
        "只复制下方公共提示词。若有参考，单独核对原文件摘要。无法满足时不要改题凑图。",
        "",
        "【公共提示词开始】",
        text,
        "【公共提示词结束】",
        "",
        "【逐家记录】",
    ]
    for name in PROVIDERS.values():
        lines.append(name + "　模型版本 ____　受理号 ____　原图摘要 ____　费用 ____")
    lines += [
        "",
        "保留原图，不做缩放、裁切或改色。按对应渠道导入工作台，匿名评分后揭晓。",
        "手工记录只证明操作者声明，仍须保存真实模型回执。",
    ]
    return {
        "contract": scene.contract,
        "prompt": text,
        "text": "\n".join(lines) + "\n",
        "promptSha256": proof,
        "referenceSha256": b["referenceSha256"],
        "sent": False,
    }
