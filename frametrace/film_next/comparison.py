"""56. Replay anonymized paired trials. All costs survive disqualification."""

from collections import Counter
from math import sqrt
from unicodedata import normalize

from ..advisor.datafilm import (
    boolean,
    check,
    checksum,
    choice,
    code,
    digest,
    film_compare,
    index,
    integer,
    rows,
)
from ..power_review.common import fields


def identity(value):
    return normalize("NFKC", code(value)).casefold()


def freeze(case):
    # No model names in the public record; the opaque host commitment preserves the side order.
    return digest(
        {
            k: case[k]
            for k in (
                "id",
                "kind",
                "brief",
                "mapping",
                "cap_fen",
                "cap_s",
                "left",
                "right",
                "axis",
            )
        }
    )


def _watched(view, duration):
    # Merge overlapping watches. Replaying a short segment does not count as a full view.
    seen = end = 0
    for start, stop in sorted(rows(v, 2, 2) for v in rows(view, 0, 500)):
        integer(start, 0, duration - 1)
        integer(stop, start + 1, duration)
        seen += max(0, stop - max(start, end))
        end = max(end, stop)
    return 10 * seen >= 9 * duration


def _interval(n, total):
    if not total:
        return None
    # Wilson interval for left preferences among all eligible votes (including ties).
    z = 1.96
    center = n + z * z / 2
    radius = z * sqrt(n * (1 - n / total) + z * z / 4)
    return [
        max(0, (center - radius) / (total + z * z)),
        min(1, (center + radius) / (total + z * z)),
    ]


def paired(d):
    fields(d, "cases min_votes axes")
    minimum = integer(d["min_votes"], 2, 100)
    axes = {code(s): Counter() for s in rows(d["axes"], 1, 64)}
    check(len(axes) == len(d["axes"]), "指标重复")
    records = []
    notices = []
    for key, c in index(d["cases"], hi=100).items():
        fields(c, "id kind axis brief mapping left right cap_fen cap_s pin ballots")
        kind = choice(c["kind"], ("asset", "shot", "film"))
        axis = choice(c["axis"], axes)
        cap = integer(c["cap_fen"])
        limit = integer(c["cap_s"])
        checksum(c["mapping"])
        brief = checksum(c["brief"])
        pin = freeze(c)
        reasons = []
        if c["pin"] != pin:
            reasons.append("登记后有改动")
        target = {"left": [], "right": [], "votes": [], "min_votes": minimum}
        durations = {}
        charges = {}
        authors = set()
        for side in ("left", "right"):
            a = c[side]
            if a is None:
                reasons.append("缺片及账目，费用未知")
                charges[side] = None
                continue
            fields(
                a,
                "id brief sha256 duration_ms status fees_fen labor_s licensed actor masked ms",
            )
            paid = [integer(v) for v in rows(a["fees_fen"], 1, 100)]
            labor = integer(a["labor_s"])
            status = choice(a["status"], ("ok", "failed", "truncated"))
            charges[side] = {
                "total_fen": sum(paid),
                "failed_fen": sum(paid[:-1] if status == "ok" else paid),
                "retries": len(paid) - 1,
                "labor_s": labor,
            }
            if not boolean(a["masked"]):
                reasons.append("身份暴露")
            authors.add(identity(a["actor"]))
            if code(a["id"]) != key or a["brief"] != brief:
                reasons.append("题号或输入不符")
            if labor > limit:
                reasons.append("人工超限")
            if not a["sha256"]:
                reasons.append("未取得原件")
            else:
                checksum(a["sha256"])
            durations[side] = integer(a["duration_ms"], 0, 86_400_000)
            if not durations[side]:
                reasons.append("无可播放时长")
            target[side].append(
                {
                    "id": key,
                    "prompt": brief,
                    "ms": integer(a["ms"]),
                    "status": status,
                    "contract": {
                        "brief_sha256": brief,
                        "currency": "CNY",
                        "cap_minor": cap,
                        "used_minor": sum(paid),
                        "licensed": boolean(a["licensed"]),
                    },
                }
            )
        if len(durations) == 2 and c["left"]["sha256"] == c["right"]["sha256"]:
            reasons.append("重复原件")
        seen = set()
        counted = []
        rejected = Counter()
        for ballot in rows(c["ballots"], 0, 100):
            fields(ballot, "judge blind independent pick pin left right")
            judge = identity(ballot["judge"])
            if judge in seen:
                reasons.append("重复票")
                continue
            seen.add(judge)
            if ballot["pin"] != pin:
                rejected["票与题面不符"] += 1
                continue
            if (
                judge in authors
                or not boolean(ballot["blind"])
                or not boolean(ballot["independent"])
            ):
                rejected["评委非独立盲评"] += 1
                continue
            if len(durations) < 2 or not all(
                t and _watched(ballot[k], t) for k, t in durations.items()
            ):
                rejected["双侧播放不足九成"] += 1
                continue
            pick = choice(ballot["pick"], ("left", "right", "tie"))
            counted.append(pick)
            target["votes"].append(
                {
                    "id": key,
                    "judge": judge,
                    "blind": True,
                    "independent": True,
                    "pick": pick,
                }
            )
        if durations:
            report = film_compare(target)
            reasons.extend(report["pairs"][0]["issues"])
        if reasons:
            notices.append(f"{key} 不可比")
            axes[axis]["excluded"] += 1
        else:
            axes[axis]["samples"] += 1
            axes[axis].update(counted)
        records.append(
            {
                "id": key,
                "kind": kind,
                "pin": pin,
                "issues": list(dict.fromkeys(reasons)),
                "rejected": dict(rejected),
                "charges": charges,
                "picks": [] if reasons else counted,
                "delta_ms": None if reasons else report["pairs"][0]["delta_ms"],
            }
        )
    table = []
    for name, counts in axes.items():
        n = sum(counts[k] for k in ("left", "right", "tie"))
        table.append(
            {
                "id": name,
                "votes": n,
                "samples": counts["samples"],
                "excluded": counts["excluded"],
                "preferences": {k: counts[k] for k in ("left", "right", "tie")},
                "left_wilson95": _interval(counts["left"], n),
                "comparable": n > 0,
            }
        )
    return {
        "issues": notices,
        "cases": records,
        "axes": table,
        "external_win_rate_verified": False,
        "scope": "仅复算申报的匿名映射、账目和播放区间。区间按票估算，重复评委与题内相关性未校正，不给出厂商胜率。",
    }
