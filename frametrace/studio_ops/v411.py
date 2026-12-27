from .v400 import spec, field, require, number
from .v404 import master
from .v403 import save
from .. import media
import subprocess, json, math

SPEC = spec(
    "母带响度处理",
    "单声道母带双遍测量与处理，导出独立 WAV。目标由交付方定义。",
    field("target", "目标响度 LUFS", -16, "number", min=-30, max=-12, step=1),
    field("peak", "真峰值上限 dBTP", -2, "number", min=-6, max=-1, step=1),
)


def inspect(raw, t, p):
    x = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-hide_banner",
            "-f",
            "s16le",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-i",
            "-",
            "-af",
            f"loudnorm=I={t}:TP={p}:LRA=8:print_format=json",
            "-f",
            "null",
            "-",
        ],
        input=raw,
        capture_output=True,
        timeout=180,
    )
    log = x.stderr.decode(errors="replace")
    require(not x.returncode and "{" in log, "响度测量失败")
    stats = json.loads(log[log.rfind("{") : log.rfind("}") + 1])
    vals = {
        k: float(stats[k])
        for k in ["input_i", "input_tp", "input_lra", "input_thresh", "target_offset"]
    }
    require(
        all(math.isfinite(z) for z in vals.values()),
        "无法测量响度，请核对静音和有效时长",
    )
    return vals


def run(ctx, d):
    t = number(d["target"], -30, -12)
    p = number(d["peak"], -6, -1)
    raw = master(ctx)
    before = inspect(raw, t, p)
    f = f"loudnorm=I={t}:TP={p}:LRA=8:measured_I={before['input_i']}:measured_TP={before['input_tp']}:measured_LRA={before['input_lra']}:measured_thresh={before['input_thresh']}:offset={before['target_offset']}:linear=true"
    out = media._run(
        media.FF
        + [
            "-f",
            "s16le",
            "-ar",
            "48000",
            "-ac",
            "1",
            "-i",
            "-",
            "-af",
            f,
            "-ar",
            "48000",
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        raw,
        180,
    )
    require(len(raw) == len(out), "处理改变时长，保留原声")
    after = inspect(out, t, p)
    save(ctx.out / "normalized.wav", out)
    ok = abs(after["input_i"] - t) <= 0.5 and after["input_tp"] <= p + 0.1
    return dict(
        summary=f"{before['input_i']} → {after['input_i']} LUFS",
        rows=[
            {
                "测量": label,
                "综合响度 LUFS": item["input_i"],
                "峰值 dBTP": item["input_tp"],
                "响度范围": item["input_lra"],
            }
            for label, item in [("原声", before), ("处理后", after)]
        ],
        warnings=[] if ok else ["处理后仍未进入目标范围，请人工复核。"],
        data=dict(before=before, after=after, samples=len(raw) // 2, ok=ok),
    )
