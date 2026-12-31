"""Local, explicitly scoped ZIP handoff. No project code or auto-run files."""

import hashlib
import stat
import subprocess
import time
import zipfile
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from ..advisor.datafilm import check, checksum, code, integer
from ..delivery_next.pack import GRANTS
from ..pipeline_registry.guard import digest, encoded, read_json
from ..power_review.common import fields
from ..runtime_next.ledger import ledger
from ..score.proof import manifest as score_check
from .local import (
    FF,
    MAX_BYTES,
    MOV,
    execute,
    frame_times,
    local_file,
    pcm_digest,
    save,
    sha,
    stage,
    streams,
)
from .local import read_json as read_file

WATCH = {"movie.mov", "script.md"}
EDIT = WATCH | {"project.blend", "shots.json"}
REBUILD = EDIT | {"plate.mp4", "mix.wav", "review.json", "dependencies.json"}
SETS = {"watch": WATCH, "edit": EDIT, "rebuild": REBUILD, "cost": {"cost.json"}}
SCHEMA = "frametrace.local-delivery/1"


def selected(role, contract):
    check(
        role in GRANTS and contract in GRANTS[role] and contract in SETS,
        "接收者无此合同权限",
    )
    return SETS[contract]


def snapshot(path):
    """Decoded identity, independent of creation time, muxer or container tags."""
    video, tracks = streams(path)
    check(frame_times(path, video) is None, "母带时基异常")
    check(
        len(tracks) == 1 and tracks[0]["codec_name"] == "pcm_s24le",
        "复建需要单独一条 PCM24 混音",
    )
    args = [
        *FF,
        "-v",
        "error",
        *MOV,
        "-noautorotate",
        "-i",
        str(path),
        "-map",
        "0:v",
        "-map",
        "0:a",
        "-c:v",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-fps_mode",
        "passthrough",
        "-c:a",
        "pcm_s24le",
        "-f",
        "streamhash",
        "-hash",
        "sha256",
        "pipe:1",
    ]
    hashes = execute(args).stdout.decode().strip().splitlines()
    check(len(hashes) == 2, "复建缺少音视频轨")
    return [checksum(x.split("=")[-1]) for x in hashes]


def remux(plate, mix, output, expected=None):
    """Rebuild a local MOV from a silent video plate and a PCM24 mix."""
    plate = local_file(plate)
    mix = local_file(mix)
    video, tracks = streams(plate)
    pcm, count, rate = pcm_digest(mix)
    check(
        not tracks and abs(count / rate - float(video["duration"])) < 0.001,
        "需静音画面与等长混音",
    )
    with stage(output) as tmp:
        result = tmp / "master.mov"
        execute(
            [
                *FF,
                "-v",
                "error",
                *MOV,
                "-i",
                str(plate),
                "-protocol_whitelist",
                "file",
                "-f",
                "wav",
                "-i",
                str(mix),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c",
                "copy",
                "-map_metadata",
                "-1",
                "-map_chapters",
                "-1",
                str(result),
            ]
        )
        hashes = snapshot(result)
        check(hashes[1] == pcm, "复建样点变化")
        if expected is not None:
            original = local_file(expected)
            check(hashes == snapshot(original), "复建与参考音视频内容不符")
            old, audio = streams(original)
            new, rebuilt = streams(result)
            for a, b, keys in [
                (new, old, "width height avg_frame_rate duration nb_frames start_time"),
                (rebuilt[0], audio[0], "sample_rate channels start_time duration"),
            ]:
                check(all(a[k] == b[k] for k in keys.split()), "画幅或时基发生变化")
        report = {
            "master": sha(result),
            "rgb": hashes[0],
            "pcm24": hashes[1],
            "reference_matched": expected is not None,
            "independent_acceptance": False,
        }
        save(tmp / "remux.json", report)
    return report


def native_inventory(path, trusted):
    check(
        trusted and checksum(trusted) == sha(path), "缺少经独立核对的可信原生工程摘要"
    )
    with TemporaryDirectory() as temp:
        result = Path(temp) / "inventory.json"
        worker = Path(__file__).with_name("native_worker.py").resolve()
        try:
            execute(
                [
                    "blender",
                    "--background",
                    "--factory-startup",
                    "--disable-autoexec",
                    "--offline-mode",
                    "-noaudio",
                    str(path),
                    "--python-exit-code",
                    "3",
                    "--python",
                    str(worker),
                    "--",
                    str(path),
                    str(result),
                ]
            )
            inventory = read_file(result)
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError("原生工程不能在本机离线复开，或含外部依赖") from exc
        check(
            not inventory["online"]
            and not inventory["autoexec"]
            and sha(path) == trusted,
            "离线验证失败",
        )
        return inventory


def validate_content(root, contract):
    if contract == "cost":
        return
    movie = root / "movie.mov"
    meta, audio = streams(movie)
    check(len(audio) <= 1, "可播件不可夹带独立音轨")
    check(frame_times(movie, meta) is None, "交付母带时基不符")
    decoded = execute(
        [
            *FF,
            "-v",
            "error",
            "-progress",
            "pipe:1",
            *MOV,
            "-i",
            str(movie),
            "-map",
            "0:v",
            "-map",
            "0:a?",
            "-fps_mode",
            "passthrough",
            "-f",
            "null",
            "-",
        ]
    )
    frames = [
        int(line[6:])
        for line in decoded.stdout.splitlines()
        if line.startswith(b"frame=")
    ]
    check(
        frames and frames[-1] == int(meta["nb_frames"]) and not decoded.stderr,
        "可播件解码异常",
    )
    check(
        (root / "script.md").stat().st_size <= 2_000_000
        and (root / "script.md").read_text(encoding="utf8").strip(),
        "逐句稿为空",
    )
    if contract == "watch":
        return
    with (root / "project.blend").open("rb") as handle:
        check(
            handle.read(7).startswith((b"BLENDER", b"\x28\xb5\x2f\xfd", b"\x1f\x8b")),
            "请提供原生 Blender 工程",
        )
    lines = read_file(root / "shots.json")
    check(isinstance(lines, list) and 1 <= len(lines) <= 5000, "缺少分镜")
    ids = set()
    for shot in lines:
        fields(shot, "id line page")
        key = code(shot["id"])
        check(
            key not in ids
            and integer(shot["page"], 1)
            and type(shot["line"]) is str
            and shot["line"].strip(),
            "分镜或逐句稿无效",
        )
        ids.add(key)
    if contract == "rebuild":
        dep = fields(read_file(root / "dependencies.json"), "blender ffmpeg packed")
        check(
            code(dep["blender"]) and code(dep["ffmpeg"]) and dep["packed"] is True,
            "工程需内嵌外部依赖并记录工具版本",
        )
        report = read_file(root / "review.json")
        check(
            report["schema"] == "frametrace.local-master/1"
            and report["state"] == "review"
            and not report["issues"]
            and report["source_sha256"] == sha(root / "movie.mov")
            and len(report["tracks"]) == 1
            and report["tracks"][0]["role"] == "mix"
            and report["tracks"][0]["pcm24_sha256"] == pcm_digest(root / "mix.wav")[0],
            "母带、审核记录或混音不符",
        )


def authorize(plan, role, contract, pins):
    fields(plan, "project revision grants audio_source", "ace")
    project = code(plan["project"])
    revision = integer(plan["revision"], 1)
    grants = plan["grants"]
    now = int(time.time())
    refs = {}
    for name, pin in pins.items():
        check(name in grants, f"{name} 缺少授权")
        g = fields(
            grants[name], "sha256 project revision reference contracts until revoked"
        )
        check(
            g["revoked"] is False
            and integer(g["until"], 0, 2**40) > now
            and g["project"] == project
            and integer(g["revision"], 1) == revision
            and type(g["contracts"]) is list
            and contract in g["contracts"]
            and checksum(g["sha256"]) == pin,
            f"{name} 授权过期、撤销或对象不符",
        )
        refs[name] = digest(
            [
                code(g["reference"]),
                g,
                role,
                contract,
                plan["audio_source"],
                plan.get("ace"),
            ]
        )
    return refs


def validate_score(plan, root, contract):
    source = plan["audio_source"]
    check(
        source in ("other", "ace") and ("ace" in plan) == (source == "ace"),
        "明确音源并提供相应许可",
    )
    if source == "ace" and contract != "cost":
        score = plan["ace"]
        check(not score_check(score)["issues"], "配乐或旁白未获许可")
        for permit in score["score_rights"]["permits"]:
            elapsed = (date.today() - date.fromisoformat(permit["from"])).days
            check(0 <= elapsed < permit["days"], "当前配乐或旁白许可已失效")
        check(
            snapshot(root / "movie.mov")[1] == score["mix_pcm_sha256"],
            "配乐回执不属于此片",
        )
        if contract == "rebuild":
            check(
                sha(root / "mix.wav")
                == score["score_rights"]["score_receipt"]["mix_sha256"],
                "混音原件变化",
            )


def copy_verified(source, dest, pin, name):
    h = hashlib.sha256()
    while block := source.read(1024 * 1024):
        h.update(block)
        dest.write(block)
    check(h.hexdigest() == checksum(pin), f"{name} 文件变化")


def pack(folder, plan, role, contract, output, *, trusted_native=None):
    names = selected(role, contract)
    root = Path(folder).resolve(strict=True)
    files = {name: local_file(root / name) for name in sorted(names)}
    check(
        sum(path.stat().st_size for path in files.values()) <= MAX_BYTES - 2_000_000,
        "交接包超过容量",
    )
    pins = {name: sha(path) for name, path in files.items()}
    refs = authorize(plan, role, contract, pins)
    validate_score(plan, root, contract)
    validate_content(root, contract)
    if "project.blend" in names:
        inventory = native_inventory(files["project.blend"], trusted_native)
        if contract == "rebuild":
            check(
                inventory["camera"]
                and read_file(files["dependencies.json"])["blender"]
                == inventory["version"],
                "原生工程相机或 Blender 环境不符",
            )
    manifest = {
        "schema": SCHEMA,
        "project": plan["project"],
        "revision": plan["revision"],
        "role": role,
        "contract": contract,
        "rights": refs,
        "files": pins,
        "state": "review",
        "independent_acceptance": False,
    }
    with stage(output) as tmp:
        if contract == "cost":
            events = read_file(files["cost.json"])
            log = ledger(events)
            check(
                not log["frozen"] and events["project"] == plan["project"],
                "成本未核平或工程不符",
            )
            # Only the computed aggregate goes to the auditor, never remote IDs.
            files["cost.json"] = tmp / "cost.json"
            save(
                files["cost.json"],
                {
                    k: log[k]
                    for k in (
                        "currency",
                        "net",
                        "difference",
                        "unique",
                        "revision",
                        "totals",
                    )
                },
            )
            manifest["files"] = {"cost.json": sha(files["cost.json"])}
        if contract == "rebuild":
            with TemporaryDirectory(dir=tmp) as work:
                remux(
                    files["plate.mp4"],
                    files["mix.wav"],
                    Path(work) / "check",
                    files["movie.mov"],
                )
        archive = tmp / "delivery.zip"
        with zipfile.ZipFile(archive, "x") as z:
            for name, path in files.items():
                with (
                    path.open("rb") as src,
                    z.open(zipfile.ZipInfo(name), "w", force_zip64=True) as dst,
                ):
                    copy_verified(src, dst, manifest["files"][name], name)
            z.writestr(zipfile.ZipInfo("manifest.json"), encoded(manifest))
        check(authorize(plan, role, contract, pins) == refs, "打包时授权变更")
        receipt = {**manifest, "sha256": sha(archive)}
        save(tmp / "receipt.json", receipt)
    return receipt


def reopen(archive, expected, role, contract, output, plan, *, trusted_native=None):
    names = selected(role, contract)
    archive = local_file(archive)
    check(sha(archive) == checksum(expected), "交接包摘要不符")
    with stage(output) as tmp, zipfile.ZipFile(archive) as z:
        members = z.infolist()
        check(
            len(members) == len(names) + 1
            and set(z.namelist()) == names | {"manifest.json"},
            "重复、缺失或越权的交付件",
        )
        for m in members:
            check(
                m.orig_filename == m.filename
                and m.compress_type == zipfile.ZIP_STORED
                and 0 < m.file_size == m.compress_size
                and not m.flag_bits & 1
                and stat.S_IFMT(m.external_attr >> 16) in (0, stat.S_IFREG),
                "仅接收常规未压缩文件",
            )
        check(z.getinfo("manifest.json").file_size <= 2_000_000, "清单过大")
        sheet = fields(
            read_json(z.read("manifest.json")),
            "schema project revision role contract rights files state independent_acceptance",
        )
        check(
            sheet["schema"] == SCHEMA
            and sheet["role"] == role
            and sheet["contract"] == contract
            and sheet["state"] == "review"
            and sheet["independent_acceptance"] is False
            and sheet["project"] == plan["project"]
            and sheet["revision"] == plan["revision"]
            and set(sheet["files"]) == names,
            "交付身份或清单不符",
        )
        pins = sheet["files"].copy()
        if contract == "cost":
            pins["cost.json"] = plan["grants"]["cost.json"]["sha256"]
        check(
            sheet["rights"] == authorize(plan, role, contract, pins), "接收授权发生变化"
        )
        for name in names:
            with z.open(name) as src, (tmp / name).open("xb") as dst:
                copy_verified(src, dst, sheet["files"][name], name)
        validate_score(plan, tmp, contract)
        validate_content(tmp, contract)
        if "project.blend" in names:
            inventory = native_inventory(tmp / "project.blend", trusted_native)
            if contract == "rebuild":
                check(
                    inventory["camera"]
                    and read_file(tmp / "dependencies.json")["blender"]
                    == inventory["version"],
                    "复开环境不符",
                )
            save(tmp / "native-inventory.json", inventory)
        if contract == "rebuild":
            remux(
                tmp / "plate.mp4",
                tmp / "mix.wav",
                tmp / "reconstructed",
                tmp / "movie.mov",
            )
        check(
            sha(archive) == expected
            and authorize(plan, role, contract, pins) == sheet["rights"],
            "复开期间授权或来件变化",
        )
        save(tmp / "manifest.json", sheet)
    return sheet
