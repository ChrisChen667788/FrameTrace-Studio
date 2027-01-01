"""Seal an offline BF16 batch. 'run' is explicit, serial, and never waits on a running render."""

import argparse
import fcntl
import hashlib
import html
import os
import subprocess
import wave
from contextlib import ExitStack, contextmanager
from pathlib import Path

from frametrace.advisor.cases_core import digest, need
from frametrace.cg_cast import LOCAL, plan
from frametrace.cg_render import (
    RESERVE,
    checked_volume,
    exclusive,
    guard,
    run_child,
)
from frametrace.cg_render import digest as render_digest
from frametrace.fusion import LENGTH, sha
from tools.cg_cast import dump, load, read
from tools.cg_pickups import require_finished

LAUNCH = ("moss", "tools/speak.py", "tools/check.py", "docs/requirements.lock")


def ordinary(p):
    need(p.resolve(strict=True) == p and p.is_file(), "未找到预期的本地文件")
    return p


def fingerprint(p):
    st = ordinary(p).stat()
    return [st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns]


def package(root, model, full=False):
    manifest = ordinary(root / "manifest.json")
    launcher = ordinary(root / "prior-audio.json")
    m = load(manifest)
    need(
        Path(m["root"]) == model == model.resolve(strict=True),
        "安装根目录与核验清单不同",
    )
    launch = load(launcher)["launch"]
    need(
        set(launch) == set(LAUNCH)
        and all(sha(ordinary(model / f)) == launch[f] for f in LAUNCH),
        "原配音启动文件已变更",
    )
    py = (model / "runtime/voice/bin/python").resolve(strict=True)
    need(
        py.is_relative_to(model / "runtime")
        and os.access(py, os.X_OK)
        and os.access(model / "moss", os.X_OK),
        "运行器缺失",
    )
    revisions = []
    stamps = {}
    for name, info in zip(LOCAL["bf16"], m["packages"][:2], strict=True):
        directory = model / "models" / name
        meta = ordinary(model / "docs/revisions" / (name + ".info.json"))
        source = load(meta)
        files = {
            x["rfilename"]: x
            for x in source["siblings"]
            if "/" not in x["rfilename"] and not x["rfilename"].endswith(".py")
        }
        need(
            source["sha"] == info["revision"]
            and source["id"] == info["repo"] == "mlx-community/" + name
            and info["tensor_types"] == {"BF16": info["tensor_count"]}
            and info["tensor_count"] > 0
            and not info["config"].get("quantization")
            and set(files) == set(info["files"])
            and "config.json" in files
            and any(k.endswith(".safetensors") for k in files),
            "BF16 版本、文件或类型不匹配",
        )
        revisions.append(source["sha"])
        stamps[name + "/revision"] = sha(meta)
        for f, record in info["files"].items():
            path = directory / f
            stamp = fingerprint(path)
            spec = files[f]
            algorithm = "sha256" if "lfs" in spec else "git_blob_sha1"
            reference = spec["lfs"]["sha256"] if "lfs" in spec else spec["blobId"]
            need(
                record["full_read"] is True
                and record["actual"] == record["reference"] == reference
                and record["algorithm"] == algorithm
                and record["bytes"] == stamp[2] == spec["size"],
                "未通过全量权重核验",
            )
            if full:
                h = (
                    hashlib.sha256()
                    if algorithm == "sha256"
                    else hashlib.sha1(f"blob {stamp[2]}\0".encode())
                )
                with path.open("rb") as stream:
                    if hasattr(fcntl, "F_NOCACHE") and stamp[2] > 64 * 1024**2:
                        fcntl.fcntl(stream, fcntl.F_NOCACHE, 1)
                    for chunk in iter(lambda: stream.read(4 * 1024**2), b""):
                        h.update(chunk)
                need(
                    h.hexdigest() == reference and fingerprint(path) == stamp,
                    "权重内容不一致",
                )
            stamps[name + "/" + f] = stamp
    need(
        (model / "models" / LOCAL["bf16"][0] / "audio_tokenizer").resolve(strict=True)
        == model / "models" / LOCAL["bf16"][1],
        "编解码器链接异常",
    )
    return {
        "manifest": sha(manifest),
        "launch": launch,
        "python": sha(ordinary(py)),
        "revisions": revisions,
        "stamps": digest(stamps),
    }


def inputs(voice):
    folder = voice / "reel"
    reel = load(ordinary(folder / "reel.json"))
    need(
        len(reel["rows"]) == 12
        and digest(reel) == read(ordinary(voice / "reel.sha")).decode().strip(),
        "原批次已变更",
    )
    lines = []
    for n, row in enumerate(reel["rows"], 1):
        key = f"{n:02}"
        task = load(ordinary(folder / key / "plan.json"))
        brief = task["brief"]
        subject = task["subject"]
        route = task["routes"]["moss_local"]
        spoken = read(ordinary(folder / key / "spoken.txt")).decode()
        need(
            task == plan(brief)
            and digest(task) == row["plan"]
            and row["id"] == n
            and brief["cue"] == f"review-{n}"
            and brief["stem_sha256"] == reel["narration"]
            and brief["fps"] == 24
            and brief["budget_fen"] == 0
            and brief["use"] == "internal"
            and row["window"] == subject["window"]
            and row["text"] == subject["script"]
            and spoken == subject["spoken"] == spoken.strip()
            and route["requires"] == list(LOCAL["bf16"])
            and route["request"]
            == load(ordinary(folder / key / "moss_local.json"))["request"],
            "句稿或计划不匹配",
        )
        lines.append(
            {
                "id": key,
                "window": row["window"],
                "text": spoken,
                "plan": row["plan"],
                "request": route["request"],
            }
        )
    return {"reel": digest(reel), "mix": reel["mix"], "rows": lines}


def page(packet):
    rows = "".join(
        f"<tr><td>{row['id']}</td><td>{html.escape(row['text'])}</td><td>{(row['window'][1] - row['window'][0]) / 48000:.2f} s</td></tr>"
        for row in packet["rows"]
    )
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>镜证 · 本地配音待办</title>
    <style>body{{background:#11171a;color:#eef3f6;margin:5% auto;max-width:820px;padding:0 16px;font:16px/1.6 system-ui}}h1{{font-size:26px}}small,a{{color:#b8dfe9}}td,th{{text-align:left;border-bottom:1px solid #364447;padding:11px 6px}}table{{width:100%}}td:last-child{{white-space:nowrap}}strong{{color:#efbe79}}code{{word-break:break-all}}</style>
    <small>FRAMETRACE　/　MOSS LOCAL 1.5 BF16　·　48 kHz</small>
    <h1>球磨装配 · 本地配音计划</h1>
    <strong>零云端订单 · 未签收</strong>
    <p>这份计划不启动合成。待精渲及补片结束后才能单独执行。已有原片干声与混音可在<a href="../../voice/reel/index.html">复听页</a>逐句核对。下表为原定时长，实际合成另验。</p>
    <table><thead><tr><th>句</th><th>朗读稿</th><th>句窗</th></tr></thead><tbody>{rows}</tbody></table>
    <p><a href="batch.json">批次清单</a>　核对摘要 <code>{digest(packet)}</code></p>
    <p>完成一段后同目录会增加对应的 WAV、模型 JSON 和核验记录。音色授权、转写和真实盲评必须另行处理。</p></html>""".encode()


def seal(dest, packet):
    dest.mkdir(mode=0o700)
    for row in packet["rows"]:
        dump(dest / (row["id"] + ".txt"), row["text"].encode())
    dump(dest / "batch.json", packet)
    dump(dest / "index.html", page(packet))


def verify_draft(dest, packet, pin):
    need(
        digest(packet) == pin
        and load(ordinary(dest / "batch.json")) == packet
        and read(ordinary(dest / "index.html")) == page(packet),
        "批次或安装发生变化",
    )
    for row in packet["rows"]:
        need(
            read(ordinary(dest / (row["id"] + ".txt"))) == row["text"].encode(),
            "封装稿变化",
        )


@contextmanager
def idle(folders):
    with ExitStack() as stack:
        for d in folders:
            fd = stack.enter_context(ordinary(d / "run.lock").open("rb"))
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as err:
                raise ValueError("精渲、后处理或本地合成仍在运行") from err
            need(
                os.path.samestat(os.fstat(fd.fileno()), (d / "run.lock").stat()),
                "锁已变化",
            )
        yield


def finished(q, finish, packet):
    require_finished(q, {"job": packet["job"]}, LENGTH)
    status = load(ordinary(finish / "state.json"))
    movie = ordinary(finish / "inspection-uhd.mp4")
    need(
        status["identity"]["job"] == packet["job"]
        and status["identity"]["mix"] == packet["mix"]
        and status["state"] in ("manual_review", "screening_only")
        and status["film"] == sha(movie),
        "后处理未完或混音有变",
    )
    proof = load(ordinary(finish / "proof.json"), 8_000_000)
    need(
        proof["film"]["sha256"] == status["film"] and len(proof["frames"]) == LENGTH,
        "后处理复验不完整",
    )
    return status["film"]


def check_audio(path, n, rev):
    info = load(ordinary(path.with_suffix(".json")))
    need(
        info["profile"] == "bf16"
        and [info["model"], info["codec"]] == list(LOCAL["bf16"])
        and [info["revision"], info["codec_revision"]] == rev
        and info["reference_provided"] is False
        and info["offline"] is True
        and info["characters"] == n
        and info["language"] == "Chinese"
        and info["seed"] == 42
        and info["stream"] is False
        and info["file"] == path.name
        and info["sha256"] == sha(ordinary(path)),
        "模型回执不匹配",
    )
    with wave.open(str(path), "rb") as f:
        count = f.getnframes()
        need(
            (f.getframerate(), f.getnchannels(), f.getsampwidth(), f.getcomptype())
            == (48000, 2, 2, "NONE")
            and (info["sample_rate"], info["channels"], info["frames"])
            == (48000, 2, count)
            and 0 < count <= 60 * 48000
            and abs(info["duration_s"] - count / 48000) < 0.0001,
            "音频格式或时长异常",
        )
        data = f.readframes(count)
        need(len(data) == count * 4 and any(data), "音频截断或静音")
    return info["sha256"]


def run_line(dest, model, row, pin, rev, film, preflight):
    key = row["id"]
    wav = dest / (key + ".wav")
    raw = wav.with_suffix(".json")
    record = dest / (key + ".receipt.json")
    resumed = record.exists()
    if not resumed:
        need(
            not wav.exists()
            and not raw.exists()
            and not any(p.is_symlink() for p in (wav, record, raw)),
            "残留无回执文件，人工核查",
        )
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"}
        run_child(
            [
                "nice",
                "-n",
                "15",
                str(model / "moss"),
                "--model",
                "bf16",
                "--file",
                str(dest / (key + ".txt")),
                "--out",
                str(wav),
            ],
            check=True,
            env=env,
            stdin=subprocess.DEVNULL,
        )
        preflight()
    audio = check_audio(wav, len(row["text"]), rev)
    receipt = {
        "batch": pin,
        "id": key,
        "request": row["request"],
        "film": film,
        "audio": audio,
        "original": sha(raw),
        "signed_off": False,
        "voice_rights": "unverified",
        "eligible": False,
    }
    if resumed:
        need(load(ordinary(record)) == receipt, "旧回执不符")
    else:
        dump(record, receipt)
    return receipt


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=("plan", "run"))
    p.add_argument("project", type=Path)
    p.add_argument("queue", type=Path)
    p.add_argument("--pin")
    args = p.parse_args()
    base = checked_volume()
    root, q = args.project, args.queue
    need(
        base
        and root.parent == base / "projects"
        and q.parent == base / "render"
        and all(x.resolve(strict=True) == x for x in (root, q, root / "cast-now")),
        "只能在已配置的工作盘上执行",
    )
    model = base.parent / "Voice/MOSS-TTS"
    finish = root / "video/finish"
    dest = root / "cast-now/local"
    device = base.stat().st_dev

    def build(full=False):
        cfg = load(ordinary(q / "plan.json"))
        job = cfg["job"]
        need(
            job == render_digest({k: v for k, v in cfg.items() if k != "job"})
            and cfg["fps"] == 24
            and cfg["width"] == 3840,
            "队列规格错误",
        )
        return {
            "schema": "frametrace.local-bf16.v1",
            "job": job,
            "model": package(root / "weights-now", model, full),
            **inputs(root / "voice"),
            "signed_off": False,
            "orders": 0,
        }

    packet = build()
    pin = digest(packet)
    if args.action == "plan":
        guard(dest.parent, RESERVE + 512 * 1024**2, device)
        seal(dest, packet)
        verify_draft(dest, packet, pin)
        print(pin)
        return
    need(args.pin == pin and dest.resolve(strict=True) == dest, "请核对批次摘要或目录")
    job = packet["job"]
    with idle([q, base / "render" / ("follow-" + job), finish]), exclusive(dest):

        def safe():
            need(
                checked_volume() == base,
                "工作盘已变更",
            )
            guard(dest, RESERVE + 512 * 1024**2, device)
            verify_draft(dest, build(), pin)

        need(not (dest / "PAUSE").exists(), "配音批次已暂停")
        safe()
        film = finished(q, finish, packet)
        media = [
            q / "status.json",
            q / "assembly.mp4",
            finish / "state.json",
            finish / "proof.json",
            finish / "inspection-uhd.mp4",
        ]
        snapshot = [fingerprint(p) for p in media]
        verify_draft(dest, build(full=True), pin)
        for row in packet["rows"]:
            need(not (dest / "PAUSE").exists(), "配音批次已暂停")
            need(snapshot == [fingerprint(p) for p in media], "制作期间影片已变更")
            safe()
            run_line(dest, model, row, pin, packet["model"]["revisions"], film, safe)


if __name__ == "__main__":
    main()
