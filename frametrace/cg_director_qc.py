"""Second opinion on both sides of assembly cuts. No approval or render actions."""

from .cg_cutcheck import tile_delta
from .cg_gate import check
from .fusion import CUTS, LENGTH, NAMES, moment, shutter_for

SIDES = tuple((f, f + 1) for cut in CUTS[1:] for f in (cut - 2, cut))
ACTIONS = {
    "order": "按原始帧编号核对导出顺序与重复帧，先排除混批或错片。",
    "native": "检查原生十位亮度变化区，复看材质、灯光和遮挡变化。",
    "drift": "分离快门切换与缓存影响，对照冷启动参考，检查异常亮暗突变。",
    "texture": "核查局部细节突降或突升，检查失焦、降噪及运动模糊。",
}


def covered(prefix):
    check(type(prefix) is int and 1 <= prefix <= LENGTH, "净片长度异常")
    return [pair for pair in SIDES if pair[-1] <= prefix]


def _tiles(rgb):
    import numpy as np

    h, w, c = rgb.shape
    check(
        rgb.dtype == np.uint8
        and c == 3
        and h % 9 == w % 16 == 0
        and h >= 18
        and w >= 32,
        "需要可分块的 RGB8 原帧",
    )
    return rgb.astype("f4").reshape(9, h // 9, 16, w // 16, 3).transpose(0, 2, 1, 3, 4)


def _distance(a, b):
    """Combine full-frame error with the most changed tile to catch small shifts."""
    import numpy as np

    d = np.abs(a - b).mean(axis=(2, 3, 4))
    return float(0.7 * d.mean() + 0.3 * d.max())


def order_evidence(candidate, archived):
    """Two by two frame cost. Never certify identity for static or unmatched pairs."""
    import numpy as np

    check(
        len(candidate) == len(archived) == 2
        and len({x.shape for x in (*candidate, *archived)}) == 1,
        "帧对数量或尺寸不匹配",
    )
    a, b = [[_tiles(v) for v in frames] for frames in (candidate, archived)]
    cost = np.array([[_distance(i, j) for j in b] for i in a])
    separation = _distance(*b)
    same, opposite = cost.diagonal(), cost[:, ::-1].diagonal()
    best = cost.argmin(axis=1).tolist()
    if separation < 0.25:
        verdict = "indeterminate" if cost.min(axis=1).max() <= 3 else "unmatched"
    elif cost.min(axis=1).max() > min(4, 0.6 * separation + 0.15):
        verdict = "unmatched"
    elif np.abs(same - opposite).min() < max(0.1, 0.15 * separation):
        verdict = "indeterminate"
    elif best == [0, 1]:
        verdict = "aligned"
    elif best == [1, 0]:
        verdict = "swapped"
    else:
        verdict = "repeated"
    return {
        "cost": cost.round(4).tolist(),
        "separation": round(separation, 4),
        "verdict": verdict,
    }


def _signal(rgb):
    import numpy as np

    y = (_tiles(rgb) * np.array([0.2126, 0.7152, 0.0722], dtype="f4")).sum(axis=-1)
    detail = sum(np.abs(np.diff(y, axis=ax)).mean(axis=(2, 3)) for ax in (2, 3)) / 2
    return y.mean(axis=(2, 3)), detail


def _temporal(frames):
    import numpy as np

    check(len(frames) == 2 and frames[0].shape == frames[1].shape, "参考尺寸不一致")
    (ya, ea), (yb, eb) = map(_signal, frames)
    return yb - ya, np.log2((eb + 2) / (ea + 2)), np.maximum(ea, eb)


def _native_texture(native):
    """Changes hidden by downscaling or signed cancellation, processed a tile row at a time."""
    import numpy as np

    a, b = native
    h, w = a.shape
    out = {}
    for row in range(9):
        first, last = row * h // 9, (row + 1) * h // 9
        before, after = (
            v[first:last].reshape(h // 9, 16, w // 16).astype("i2") for v in (a, b)
        )
        delta = after - before
        mad = np.abs(delta).mean(axis=(0, 2))
        bias = np.abs(delta.mean(axis=(0, 2)))
        # Strong opposing changes may be motion, not necessarily a texture defect.
        for col in np.flatnonzero((mad >= 64) & (bias <= mad * 0.25)):
            out[(row, int(col))] = round(float(mad[col]), 3)
    return out


def inspect_side(pair, native, previews, archived, reference):
    """A uses native Y. B uses temporal change against an independent reference."""
    import numpy as np

    check(
        len(pair) == 2 and all(type(f) is int for f in pair) and tuple(pair) in SIDES,
        "必须是切点同一侧的两个连续帧",
    )
    camera = NAMES[moment(pair[0])[0]]
    order = order_evidence(previews, archived)
    primary = tile_delta(*native)
    residual = _native_texture(native)
    tw, th = primary["tile_wh"]
    raw = {(t["y"] // th, t["x"] // tw): t["mean_change"] for t in primary["tiles"]}
    delta, detail, peak = _temporal(previews)
    cold, cold_detail, _ = _temporal(reference)
    drift = np.abs(delta - cold) >= 18
    texture = (np.abs(detail) >= 1) & (np.abs(detail - cold_detail) >= 1) & (peak >= 6)
    regions = []
    why = set()
    if order["verdict"] != "aligned":
        why.add("order")
    for row in range(9):
        for col in range(16):
            cell = (row, col)
            flags = [
                k
                for k, v in (
                    ("native", cell in raw),
                    ("drift", drift[cell]),
                    ("texture", texture[cell] or cell in residual),
                )
                if v
            ]
            if not flags:
                continue
            why.update(flags)
            regions.append(
                {
                    "flags": flags,
                    "bbox_2d": [
                        round(1000 * x / d)
                        for x, d in ((col, 16), (row, 9), (col + 1, 16), (row + 1, 9))
                    ],
                    "xywh": [col * tw, row * th, tw, th],
                    "native_dy10": raw.get(cell),
                    "opposing_motion_mad10": residual.get(cell),
                    "cold_reference_flag": bool(drift[cell] or texture[cell]),
                    "preview_dy8": round(float(delta[cell]), 2),
                    "reference_dy8": round(float(cold[cell]), 2),
                    "detail_log2": round(float(detail[cell]), 3),
                    "reference_detail_log2": round(float(cold_detail[cell]), 3),
                }
            )
    secondary = drift | texture
    return {
        "frames": list(pair),
        "camera": camera,
        "shutter": [shutter_for(f) for f in pair],
        "order": order,
        "regions": regions,
        "native_count": len(raw),
        "opposing_motion_count": len(residual),
        "reference_count": int(secondary.sum()),
        "overlap_count": sum(int(secondary[cell]) for cell in raw),
        "suggestions": [v for k, v in ACTIONS.items() if k in why],
        "review": bool(why),
    }
