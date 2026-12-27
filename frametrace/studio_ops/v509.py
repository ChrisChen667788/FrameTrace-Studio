from ..production import *
import os, shutil

SPEC = spec(
    "个人模型接入盘点",
    "仅检测服务进程内是否已配置指定环境变量和本机工具。不访问供应商、不验证额度、不读取凭据内容。",
    option(
        "provider", "供应商", "全部", "OpenAI", "MiniMax", "Tripo", "火山方舟", "MOSS"
    ),
)
ROUTES = {
    "OpenAI": ("OPENAI_API_KEY", "静帧设计", "Blender 棚拍"),
    "MiniMax": ("MINIMAX_API_KEY", "录音、效果图", "本机旁白"),
    "Tripo": ("TRIPO_API_KEY", "外观候选", "参数化建模"),
    "火山方舟": ("ARK_API_KEY", "生成切片、知识视频", "本机成片"),
    "MOSS": ("MOSS_MODEL_DIR", "本地语音模型", "本机旁白"),
}


def run(ctx, d):
    rows = []
    for name, (key, cap, fallback) in ROUTES.items():
        if d["provider"] in ("全部", name):
            rows.append(
                {
                    "路线": name,
                    "用途": cap,
                    "状态": "已声明，未联调" if key in os.environ else "未声明",
                    "本机替代": fallback,
                }
            )
    need(rows, "不支持该供应商")
    for key in ["ffmpeg", "ffprobe", "blender", "say"]:
        ok = (
            bool(shutil.which(key))
            or key == "blender"
            and Path("/Applications/Blender.app/Contents/MacOS/Blender").is_file()
        )
        rows.append(
            {
                "路线": key,
                "用途": "本机进程",
                "状态": "发现可执行文件" if ok else "未找到",
                "本机替代": "—",
            }
        )
    dump(ctx, "availability.json", rows)
    return result(
        "本机能力盘点完成 · 未调用远程服务", rows, ["变量存在不代表已经授权或实际可用"]
    )
