"""Participant actions for a trusted, locally frozen V301 exercise. Never start the timer."""

import argparse
import io
import os
import time
import zipfile
from pathlib import Path

from frametrace.production import need

from . import handoff_study as study
from . import reopen_blend as receiver

ACTIONS = {"01-复开": "open", "02-派生": "derive", "03-打包新课": "lesson"}


def launchers(folder, anchor):
    """Do not execute programs from a transferred project or the exercise folder."""
    for title, action in ACTIONS.items():
        path = folder / (title + ".command")
        with path.open("x", encoding="utf8") as out:
            out.write(f"""#!/bin/zsh -f
set -eu
umask 077
exercise="${{0:A:h}}"
install_dir="${{FT_INSTALL:-$HOME/Developer/FrameTrace-Studio}}"
if [[ "$install_dir" != /* || ! -d "$install_dir" ]]; then
  echo "请把 FT_INSTALL 设为受信任的镜证安装目录的绝对路径。"
  exit 1
fi
install_dir="${{install_dir:A}}"
if [[ "$install_dir/" == "$exercise/"* ]]; then
  echo "请将镜证安装在练习包之外。"
  exit 1
fi
cd -- "$install_dir" || exit 1
if [[ ! -x .venv/bin/python || ! -f tools/study_steps.py ]]; then
  echo "请先在本机安装兼容的镜证工具链。"
  exit 1
fi
.venv/bin/python -B -m tools.study_steps {action} "$exercise" --anchor {anchor}
""")
        path.chmod(0o700)


def pack(folder, label, lines):
    need(
        len(lines) == 2
        and all(s.isprintable() and 0 < len(s.strip()) <= 240 for s in lines),
        "请填写两句简短的交接说明，每句 1 至 240 字",
    )
    need(label in lines[0], f"第一句需说明 {label} 的表面变化")
    child = folder / "texture-copy"
    raw = receiver.load(child / "studio.blend", study.bundle.LIMIT)
    receipt = study.decode(receiver.load(child / "receipt.json", 256 * 1024))
    archive = receiver.load(child / "handoff.zip", study.bundle.LIMIT)
    files = study.check_package(archive, receipt, receipt["manifest_sha256"])
    need(files["studio.blend"] == raw, "编辑副本与派生包不一致")
    body = io.BytesIO()
    with zipfile.ZipFile(body, "w", compression=zipfile.ZIP_DEFLATED) as z:
        z.writestr("studio.blend", raw)
        z.writestr("新课.txt", "\n".join(lines).encode("utf8"))
    need(body.tell() <= study.bundle.LIMIT, "课程文件超限")
    with (folder / "lesson.zip").open("xb") as out:
        out.write(body.getvalue())


def take(action, root, anchor):
    def read(name, size=256 * 1024):
        return receiver.load(root / name, size)

    raw_plan = read("plan.json")
    need(study.digest(raw_plan) == anchor, "任务书摘要不同，请向出题人核对")
    plan = study.decode(raw_plan)
    source = read("handoff.zip", study.bundle.LIMIT)
    need(
        study.digest(source) == plan["source"]
        and study.digest(read("receipt.json")) == plan["receipt"]
        and study.digest(read("replacement.png", 6 * 1024**2)) == plan["texture"]
        and study.digest(read("任务书.txt")) == plan["brief"],
        "题目材料与冻结记录不同",
    )
    if action == "prepare":
        need(
            study.freeze(
                source,
                read("receipt.json"),
                read("任务书.txt", 16384),
                plan["label"],
                read("replacement.png", 6 * 1024**2),
            )
            == {**plan, "baseline": None},
            "任务材料与原始工程不匹配",
        )
        launchers(root, study.digest(raw_plan))
        return

    def call(step, origin, destination, *options):
        code = receiver.main(
            [
                step,
                str(origin / "handoff.zip"),
                "--receipt",
                str(origin / "receipt.json"),
                "--out",
                str(root / destination),
                *options,
            ]
        )
        need(code == 0, "没有完成这一步，请记录原因。已有目录会保留，不会覆盖")

    if action == "open":
        print("正在离线复开原生工程，等待时可在计时页选择机器等待。", flush=True)
        started = time.time_ns() // 1_000_000
        call("reopen", root, "reopen")
        finished = time.time_ns() // 1_000_000
        # A static successful reinspection otherwise has the exact receipt of the
        # original export. Keep a distinct, plan-bound observation on this copy.
        step = study.decode(read("reopen/receipt.json"))
        files = study.check_package(source, step, plan["manifest"])
        step["observation"] = {
            "plan": anchor,
            "started_ms": started,
            "finished_ms": finished,
        }
        with (root / "reopen" / "studio.blend").open("xb") as out:
            out.write(files["studio.blend"])
        temp = root / "reopen" / "observation.tmp"
        with temp.open("xb") as out:
            out.write(study.encode(step))
        temp.replace(root / "reopen" / "receipt.json")
        print(
            "原生工程八机位复开成功。请回计时页恢复人工计时，确认原工程后进入派生环节。"
        )
        return
    study.check_package(
        source, study.decode(read("reopen/receipt.json")), plan["manifest"]
    )
    if action == "derive":
        need(
            input("仅用随题自制贴图进行本次内部练习。确认请键入 Y 并回车﹥")
            .strip()
            .upper()
            == "Y",
            "已取消派生",
        )
        target = root / "label-copy"
        if target.exists():
            need(not target.is_symlink(), "不支持链接目录")
            prior = study.decode(read("label-copy/receipt.json"))
            need(
                prior.get("parent_manifest_sha256") == plan["manifest"]
                and prior.get("label") == plan["label"],
                "先前的副本与任务不同",
            )
            study.check_package(
                read("label-copy/handoff.zip", study.bundle.LIMIT),
                prior,
                prior["manifest_sha256"],
            )
        else:
            call("edit", root, "label-copy", "--label", plan["label"])
        call(
            "retexture",
            target,
            "texture-copy",
            "--texture",
            str(root / "replacement.png"),
            "--consent",
        )
        study.check_chain(plan, root)
        print(
            "改标和换图已复开。请恢复人工计时，查看 texture-copy 中的工程，再打开 03-打包新课。"
        )
        return
    study.check_chain(plan, root)
    pack(
        root,
        plan["label"],
        [
            input(f"第一句，写明 {plan['label']} 的表面变化﹥"),
            input("第二句，说明怎样换机位复查﹥"),
        ],
    )
    print("已生成 lesson.zip。请返回计时页选择该文件并保存计时记录。")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", *ACTIONS.values()])
    parser.add_argument("folder", type=Path)
    parser.add_argument(
        "--anchor", required=True, help="独立核对过的 plan.json SHA-256"
    )
    args = parser.parse_args()
    os.umask(0o077)
    try:
        take(args.action, args.folder.resolve(strict=True), args.anchor)
    except (OSError, ValueError, KeyError, TypeError, EOFError) as exc:
        parser.exit(1, f"未完成 · {exc}\n")


if __name__ == "__main__":
    main()
