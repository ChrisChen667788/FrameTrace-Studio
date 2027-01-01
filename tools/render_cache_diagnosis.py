"""只读对照两份成片 quality.json。按镜号匹配，输出只用从 1 开始的行号定位。"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

LIMIT = 4 * 1024**2
ENV = ("renderer_sha256", "font_hashes", "ffmpeg", "pillow")
HITS = ("picture_cached", "audio_cached", "mux_cached", "cached")
STATUS = {"local_tingting", "unavailable", "off"}
REASONS = {
    "hit",
    "missing_payload",
    "missing_digest",
    "malformed_digest",
    "empty_payload",
    "digest_mismatch",
    "entry_changed",
    "symlink",
}


def _trace(row):
    """Old reports have no trace. Never echo arbitrary fields embedded in reports."""
    if "cache_trace" not in row:
        return None
    t = row["cache_trace"]
    if not (
        type(t) is dict
        and type(t.get("picture")) is str
        and t["picture"] in REASONS
        and type(t.get("mux")) is str
        and t["mux"] in REASONS | {"off"}
        and type(t.get("audio")) is list
        and len(t["audio"]) <= 5000
        and all(type(r) is str and r in REASONS for r in t["audio"])
        and t.get("timing") in ("voice", "measured_muted", "estimate")
        and type(t.get("failed")) is bool
        and type(t.get("retry")) is bool
    ):
        raise ValueError("缓存诊断字段异常")
    return {k: t[k] for k in ("picture", "mux", "audio", "timing", "failed", "retry")}


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("报告含重复字段")
    return result


def _invalid_number(_):
    raise ValueError("报告包含非有限数值")


def load(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("需要本机常规文件")
    with path.open("rb") as stream:
        raw = stream.read(LIMIT + 1)
    if len(raw) > LIMIT:
        raise ValueError("报告超出 4 MiB")
    try:
        return json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique,
            parse_constant=_invalid_number,
        )
    except (ValueError, RecursionError):
        raise ValueError("报告不是有效 JSON") from None


def _index(report):
    if (
        not isinstance(report, dict)
        or not isinstance(report.get("shots"), list)
        or not report["shots"]
    ):
        raise ValueError("缺少镜头列表")
    fps = report.get("fps")
    if (
        type(fps) not in (int, float)
        or not 0.001 <= fps <= 10000
        or not math.isfinite(fps)
    ):
        raise ValueError("帧率错误")
    audio = report.get("audio")
    status = report.get("audio_status")
    if type(audio) is not bool or (
        status is not None
        and (
            not isinstance(status, str)
            or status not in STATUS
            or (status == "local_tingting") != audio
        )
    ):
        raise ValueError("音频模式错误")
    seen = set()
    entries = {}
    for n, row in enumerate(report["shots"], 1):
        sid = row.get("id") if isinstance(row, dict) else None
        if (
            not isinstance(sid, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", sid)
            or sid.lower() in seen
        ):
            raise ValueError("镜头编号缺失或重复")
        seen.add(sid.lower())
        frames = row.get("frames")
        if (
            type(frames) is not int
            or not 0 < frames < 2**53
            or any(type(row[k]) is not bool for k in HITS if k in row)
        ):
            raise ValueError("镜头时长或缓存标记错误")
        for key in ("picture_key", "background_sha256", "sha256"):
            if (
                key in row
                and not (key == "background_sha256" and row[key] is None)
                and not (
                    isinstance(row[key], str) and re.fullmatch("[a-f0-9]{64}", row[key])
                )
            ):
                raise ValueError("镜头摘要格式错误")
        entries[sid] = (n, row)
    return entries


def _delta(a, b, keys):
    return {
        k: (
            "unknown"
            if k not in a or k not in b
            else "same"
            if a[k] == b[k]
            else "changed"
        )
        for k in keys
    }


def _snapshot(report, entry):
    if entry is None:
        return None
    n, row = entry
    hits = {key: row.get(key) for key in HITS}
    if not report["audio"]:
        hits["audio_cached"] = hits["mux_cached"] = None
    expected = [hits["picture_cached"]]
    if report["audio"]:
        expected.extend([hits["audio_cached"], hits["mux_cached"]])
    return {
        "row": n,
        "frames": row["frames"],
        "seconds": round(row["frames"] / report["fps"], 6),
        "trace": _trace(row),
        **hits,
        "cache_flags_consistent": None
        if None in expected or hits["cached"] is None
        else hits["cached"] == all(expected),
    }


def _totals(report, items):
    rows = [r for _, r in items.values()]
    reason = report.get("audio_fallback")
    if reason not in (
        None,
        "TimeoutExpired",
        "ValueError",
        "OSError",
        "RuntimeError",
        "local_unavailable",
    ):
        raise ValueError("声音回退记录异常")
    counts = {}
    for key in HITS:
        if key in ("audio_cached", "mux_cached") and not report["audio"]:
            counts[key] = None
        else:
            counts[key] = {
                "hit": sum(r.get(key) is True for r in rows),
                "miss": sum(r.get(key) is False for r in rows),
                "unknown": sum(key not in r for r in rows),
            }
    frames = sum(r["frames"] for r in rows)
    return {
        "count": len(rows),
        "frames": frames,
        "seconds": round(frames / report["fps"], 6),
        "fps": report["fps"],
        "audio": report["audio"],
        "audio_status": report.get("audio_status"),
        "audio_fallback": reason,
        "all_picture_missed": None
        if counts["picture_cached"]["unknown"]
        else counts["picture_cached"]["miss"] == len(rows),
        **counts,
    }


def diagnose(before, after):
    old, new = _index(before), _index(after)
    rows = []
    for sid in [*new, *(k for k in old if k not in new)]:
        left, right = old.get(sid), new.get(sid)
        result = {"before": _snapshot(before, left), "after": _snapshot(after, right)}
        if left is None or right is None:
            result["observation"] = "added" if right else "removed"
        else:
            change = _delta(
                left[1],
                right[1],
                (
                    "picture_key",
                    "frames",
                    "background_sha256",
                    "insert_in_frame",
                    "panel",
                    "start_frame",
                    "sha256",
                ),
            )
            change["duration"] = (
                "same"
                if left[1]["frames"] * after["fps"]
                == right[1]["frames"] * before["fps"]
                else "changed"
            )
            hit = right[1].get("picture_cached")
            if hit is False:
                observation = "picture_miss_key_" + change["picture_key"]
            elif hit is True:
                observation = {
                    True: "reused"
                    if result["after"]["cache_flags_consistent"] is not False
                    else "conflicting_flags",
                    False: "picture_hit_not_fully_reused",
                    None: "picture_hit_reuse_unknown",
                }[right[1].get("cached")]
            else:
                observation = "picture_hit_unknown"
            result.update(change=change, observation=observation)
        rows.append(result)
    return {
        "match": "按 id 精确匹配，row 为各自报告中从 1 开始的镜头序号。",
        "before": _totals(before, old),
        "after": _totals(after, new),
        "environment": _delta(before, after, ENV),
        "sequence": _delta(
            before,
            after,
            ("width", "height", "fps", "theme", "audio", "audio_status", "sha256"),
        ),
        "shots": rows,
        "limits": [
            "画面签名覆盖渲染环境、主题、文案、配图、字幕时点及帧数等。签名变化无法定位未记录的输入差异。",
            "picture_cached 表示画面命中。cached 表示整镜复用，有声时还需音频与混流同时命中。rendered 列表不能直接等同于画面重绘。",
            "无声时音频与混流标为 null。缺项记 unknown 或 null。sha256 对比成片或镜头文件，不证明画面相同。",
            "trace 记录各层读取结果。measured_muted 表示保留实测句窗的无声预演。缺失旧日志时不能推断负载或其他成因。",
        ],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args(argv)
    try:
        result = diagnose(load(args.before), load(args.after))
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, OSError, RecursionError, OverflowError):
        print(
            "无法核对两份成片报告，请检查格式、编号、帧率和缓存字段。", file=sys.stderr
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
