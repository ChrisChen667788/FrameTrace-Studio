"""Patch-level regressions, without sending text or files to external services."""

import pytest
from frametrace.studio_ops import v510, v515


@pytest.mark.parametrize(
    "phrase, kind, expected",
    [
        ("Hold off on the assessment", "cad", "已取消"),
        ("先别打开盲孔底板", "cad", "已取消"),
        ("暂停录音任务", "film", "已取消"),
        ("Check invoices or reserve the budget", "film", "找到多个意图"),
        ("装配树还是爆炸图", "cad", "找到多个意图"),
        ("请支付这份账单", "film", "本机未提供"),
        ("Buy five washers", "cad", "本机未提供"),
        ("Import an engineering drawing", "film", "当前项目类型不匹配"),
        ("Quick lookup", "cad", "未识别"),
    ],
)
def test_no_single_suggestion(phrase, kind, expected):
    _, reason = v510.route(phrase, kind)
    assert reason.startswith(expected)


def test_normalize_and_record_unknown(fake_ctx):
    assert v510.route("Ｃｈｅｃｋ　Ｃｏｌｌｉｓｉｏｎｓ", "cad") == (["v210"], "待确认")
    r = v515.run(
        fake_ctx,
        dict(
            cases=[
                dict(
                    id="01",
                    kind="cad",
                    language="en",
                    prompt="buy two washers",
                    expected="MISS",
                )
            ]
        ),
    )
    assert r["data"]["languages"]["en"]["hits"] == 1
    assert not r["data"]["qualified"]
