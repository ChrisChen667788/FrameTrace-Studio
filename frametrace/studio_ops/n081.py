from ..enterprise8.ark import plan
from ..production import spec, result, text, area, num, need, dump, fingerprint
from .v500 import code, positive

SPEC = spec(
    "方舟请求预检与离线委托",
    "生成可由服务端 CLI 读取的文本任务，工作台不联网。请勿输入私有材料、密钥或链接。",
    text("order", "唯一业务号", "ARK-001"),
    text("title", "标题", "工艺小课"),
    area(
        "prompt",
        "已脱敏的纯文字",
        "做一条 60 秒中文科普短片，解释如何核对装配示意图中的定位标记。请保留关键事实。",
    ),
    num("hold", "估计预占 · 分", 300, 1, 10000000, step=1),
    num("cap", "账本预算 · 分", 2000, 1, 10000000, step=1),
)


def run(ctx, d):
    body = plan(d["order"], d["title"], d["prompt"])
    need(positive(d["hold"]) <= positive(d["cap"]), "预占超过预算")
    dump(
        ctx,
        "job.json",
        dict(
            order=code(d["order"]),
            title=body["create"]["title"],
            prompt=body["submit"]["events"][0]["content"][0]["text"],
            hold=d["hold"],
            cap=d["cap"],
        ),
    )
    dump(ctx, "requests.json", body)
    return result(
        "请求已生成 · 尚未提交",
        [
            dict(
                场景=body["create"]["scene"],
                正文字符=len(d["prompt"]),
                预占分=d["hold"],
            )
        ],
        ["本机预占不代表供应商账单或费用上限。"],
        digest=fingerprint(body),
        order=code(d["order"]),
        sent=False,
    )
