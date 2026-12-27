"""Editorial screening rules, independent of any one speech recognizer or font."""

import re
import unicodedata

from .production import need, expect, real

_UNITS = r"(?:k[WVA]|M[WVA]|Hz|m[m²³]|cm|kg|Pa|MPa|rpm|℃|°C|%|千瓦|兆瓦|毫米|摄氏度|兆帕|吨每小时)"
_NUM = r"[\d.]+"
_PARTS = re.compile(r"[A-Za-z]+|[0-9]|[^\W_]", re.UNICODE)
_TERMS = (
    "萤石",
    "氟化钙",
    "逆流换热",
    "发卡行",
    "账单日",
    "电力",
    "换热器",
    "还款日",
    "千瓦时",
    "质量流量",
    "热容流率",
)


def broken(caption, terms=()):
    """Detect separated tokens, glossary words, and orphan punctuation at explicit wraps."""
    need(type(terms) in (list, tuple) and len(terms) <= 128, "术语最多 128 项")
    words = (*_TERMS, *(expect(word, 48) for word in terms))
    rows = [
        unicodedata.normalize("NFKC", line.strip()) for line in caption.splitlines()
    ]
    for i, (a, b) in enumerate(zip(rows, rows[1:]), 1):
        reason = None
        if a and b:
            if b[0] in "，。、；：？！）】,.!?;:)]" or a[-1] in "（【([":
                reason = "标点悬挂"
            elif re.search(r"[A-Za-z0-9_.-]$", a) and re.match(r"[A-Za-z0-9_]", b):
                reason = "字母或数字在行间断开"
            elif re.search(_NUM + r"$", a) and re.match(_UNITS, b):
                reason = "数值与单位分行"
            else:
                for raw in words:
                    word = unicodedata.normalize("NFKC", raw)
                    if any(
                        a.endswith(word[:k]) and b.startswith(word[k:])
                        for k in range(1, len(word))
                    ):
                        reason = "术语分行 · " + raw
                        break
        if reason:
            yield {"line": i, "reason": reason, "boundary": a[-12:] + " / " + b[:12]}


def reading(spoken, caption, frames, limit, terms=()):
    real(limit, 1, 30)
    need(type(frames) is int and frames > 0, "缺少朗读窗口")
    count = len(_PARTS.findall(unicodedata.normalize("NFKC", spoken)))
    rate = count * 24 / frames
    return dict(
        units=count,
        frames=frames,
        units_per_second=round(rate, 3),
        limit=limit,
        fast=rate > limit,
        wraps=list(broken(caption, terms)),
    )
