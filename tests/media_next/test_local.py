"""Disk-backed review, never touches personal projects, providers or external volumes."""

import json
import shutil
import subprocess
import time
import zipfile
from copy import deepcopy
from io import BytesIO

import pytest
from PIL import Image

from frametrace.media_next import examples, run
from frametrace.media_next.__main__ import main
from frametrace.media_next.examples import b64
from frametrace.media_next.exchange import SETS, pack, remux, reopen
from frametrace.media_next.local import inspect, save, sha
from frametrace.media_next.rig import bake
from frametrace.media_next.source import rebuild
from frametrace.media_next.visual import layer_task
from frametrace.power_review.common import binary, pixels, png, sha256
from frametrace.runtime_next.ledger import example

TOOLS = pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
    reason="本地媒体工具不可用",
)


def ff(*args, raw=None):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-xerror", *args],
        input=raw,
        check=True,
        timeout=30,
    )


def test_62_mask_antialias_and_hidden_pixels(tmp_path):
    spec = examples()[62]
    mask = Image.new("L", (48, 27))
    mask.paste(255, (6, 6, 16, 19))
    mask.paste(0, (9, 10, 11, 13))
    mask.putpixel((6, 6), 1)
    spec["mask"] = b64(png(mask))
    key = layer_task(spec, pixels(binary(spec["base"])))[0]
    for c in spec["candidates"]:
        assert c["task"] != key
        c["task"] = key
        img = pixels(binary(c["image"]))
        img.putpixel((9, 11), (12, 34, 56))
        c["image"] = b64(png(img))
    save(tmp_path / "request", spec)
    assert main(["layers", str(tmp_path / "request"), str(tmp_path / "result")]) == 0
    out = tmp_path / "result"
    with (
        Image.open(out / "equipment.png") as item,
        Image.open(out / "background.png") as bg,
        Image.open(out / "proof.png") as goal,
    ):
        assert item.getpixel((3, 5)) == (0, 0, 0, 0)
        bg.paste(item, (6, 6), item)
        assert bg.tobytes() == goal.tobytes()
    im = pixels(binary(spec["candidates"][1]["image"]))
    im.putpixel((6, 6), (54, 195, 146))
    spec["candidates"][1]["image"] = b64(png(im))
    result = run(62, spec)
    assert result["state"] == "blocked" and result["active"] == "base"
    spec["mask"] = b64(png(Image.new("L", mask.size, 255)))
    with pytest.raises(ValueError, match="保护框"):
        run(62, spec)


def test_camera_refuses_identity_loss_before_blender(tmp_path):
    plan = examples()[61]
    plan["shots"][0]["subject"] = "different"
    src = tmp_path / "before.blend"
    src.write_bytes(b"unchanged")
    with pytest.raises(ValueError, match="主体"):
        bake(
            src,
            {
                "resolution": [320, 180],
                "subject_object": "bar",
                "anchor": [0, 0, 0],
                "offsets": {},
                "world": [0.5, 0.5, 0.5],
                "plan": plan,
            },
            tmp_path / "copy",
            blender="true",
        )
    assert src.read_bytes() == b"unchanged" and not (tmp_path / "copy").exists()


@TOOLS
def test_visual_one_frame_defects_cross_boundary(tmp_path):
    raw = BytesIO()
    prior = None
    for i in range(721):
        im = Image.new("RGB", (48, 32), (i % 255, 80, 30))
        im.paste((110, 111, 120), (0, 0, 5, 5))
        if i == 0:
            im.save(tmp_path / "ref.png")
        if i == 600:
            im.putpixel((1, 1), (110, 111, 121))
        if i in (601, 602):
            im = Image.new("RGB", im.size)
        if i in (65, 609):
            im = prior
        raw.write(im.tobytes())
        prior = im
    movie = tmp_path / "defects.mov"
    ff(
        "-f",
        "rawvideo",
        "-s",
        "48x32",
        "-pix_fmt",
        "rgb24",
        "-r",
        "30000/1001",
        "-i",
        "pipe:0",
        "-c:v",
        "libx264rgb",
        "-crf",
        "0",
        movie,
        raw=raw.getvalue(),
    )
    contract = {
        "video": {
            "width": 48,
            "height": 32,
            "codec": "h264",
            "motion": True,
            "frames": 721,
            "fps": "30000/1001",
            "protect": [0, 0, 5, 5],
            "cuts": [0, 609],
            "events": [{"id": "near_cut", "start": 600, "end": 601}],
        },
        "tail_ms": 0,
        "tracks": [],
    }
    d = inspect(movie, contract, tmp_path / "proof", tmp_path / "ref.png")
    assert d["state"] == "blocked" and d["video"]["decoded"] == 721
    assert d["video"]["first"] == {"freeze": 65, "occlusion": 600, "black": 601}
    assert d["video"]["flagged_frames"] == 4
    frames = [
        json.loads(s)
        for s in (tmp_path / "proof" / "frames.jsonl").read_text().splitlines()
    ]
    assert (
        frames[600]["events"] == ["near_cut"]
        and not frames[601]["events"]
        and not frames[609]["issues"]
    )
    assert (tmp_path / "proof" / "occlusion-map.png").is_file()


def grant(root):
    return {
        "project": "mine",
        "revision": 3,
        "audio_source": "other",
        "grants": {
            f.name: {
                "sha256": sha(f),
                "project": "mine",
                "revision": 3,
                "contracts": [c for c, files in SETS.items() if f.name in files],
                "until": int(time.time()) + 86400,
                "revoked": False,
                "reference": "internal-fixture",
            }
            for f in root.iterdir()
            if f.is_file()
        },
    }


@pytest.fixture
def sample(tmp_path):
    r = tmp_path / "session"
    r.mkdir()
    ff(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=duration=2:rate=24:size=160x90",
        "-c:v",
        "libx264",
        r / "plate.mp4",
    )
    ff(
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=400:duration=2:sample_rate=48000",
        "-ac",
        "2",
        "-c:a",
        "pcm_s24le",
        r / "mix.wav",
    )
    remux(r / "plate.mp4", r / "mix.wav", tmp_path / "edit")
    shutil.copy(tmp_path / "edit" / "master.mov", r / "movie.mov")
    contract = {
        "video": {
            "width": 160,
            "height": 90,
            "codec": "h264",
            "motion": True,
            "frames": 48,
            "fps": "24",
        },
        "tracks": [
            {"role": "mix", "lufs": -22, "dbtp": -1, "channels": 2, "rate": 48000}
        ],
        "tail_ms": 1,
    }
    result = inspect(r / "movie.mov", contract, tmp_path / "review")
    assert result["state"] == "review" and result["tracks"][0]["samples"] == 96000
    save(r / "review.json", result)
    save(r / "shots.json", [{"id": "C001", "page": 1, "line": "第一镜"}])
    save(r / "dependencies.json", {"blender": "5.3", "ffmpeg": "8", "packed": True})
    (r / "script.md").write_text("C001 — 第一镜")
    (r / "project.blend").write_bytes(b"BLENDER-test placeholder" * 210000)
    (r / "private.txt").write_text("must not appear")
    return r, contract


@TOOLS
@pytest.mark.skipif(not shutil.which("blender"), reason="需要 Blender")
def test_all_contracts_and_reopen(sample, tmp_path):
    root, _ = sample
    native = root / "project.blend"
    with pytest.raises(ValueError, match="离线复开"):
        pack(
            root,
            grant(root),
            "editor",
            "edit",
            tmp_path / "fake",
            trusted_native=sha(native),
        )
    native.unlink()
    subprocess.run(
        [
            "blender",
            "-b",
            "--factory-startup",
            "--offline-mode",
            "--disable-autoexec",
            "--python-exit-code",
            "3",
            "--python-expr",
            (
                "import bpy,sys; bpy.ops.wm.read_factory_settings(use_empty=True); "
                "bpy.ops.mesh.primitive_cube_add(); bpy.ops.object.camera_add(); "
                "bpy.context.scene.camera=bpy.context.object; "
                "bpy.data.batch_remove(ids=list(bpy.data.libraries)); "
                "bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-1])"
            ),
            "--",
            str(native),
        ],
        check=True,
        timeout=60,
    )
    trusted = sha(native)
    from frametrace.media_next.exchange import native_inventory

    version = native_inventory(native, trusted)["version"]
    save(
        root / "dependencies.json", {"blender": version, "ffmpeg": "8", "packed": True}
    )
    policy = grant(root)
    for contract, role in [
        ("watch", "viewer"),
        ("edit", "editor"),
        ("rebuild", "editor"),
    ]:
        target = tmp_path / ("package-" + contract)
        rec = pack(root, policy, role, contract, target, trusted_native=trusted)
        assert rec["independent_acceptance"] is False and rec["state"] == "review"
        restored = tmp_path / (contract + "-opened")
        sheet = reopen(
            target / "delivery.zip",
            rec["sha256"],
            role,
            contract,
            restored,
            policy,
            trusted_native=trusted,
        )
        assert (
            set(sheet["files"]) == SETS[contract]
            and not (restored / "private.txt").exists()
        )
        for name in sheet["files"]:
            assert sha(restored / name) == sha(root / name)
        if contract == "rebuild":
            x = json.loads((restored / "reconstructed" / "remux.json").read_bytes())
            assert x["reference_matched"]
    policy["grants"]["project.blend"]["revoked"] = True
    with pytest.raises(ValueError, match="授权"):
        reopen(
            target / "delivery.zip",
            rec["sha256"],
            role,
            contract,
            tmp_path / "second",
            policy,
        )
    assert not (tmp_path / "second").exists()


@TOOLS
def test_fail_closed(sample, tmp_path):
    root, _ = sample
    p = grant(root)
    target = tmp_path / "deliver"
    with pytest.raises(ValueError, match="权限"):
        pack(root, p, "viewer", "edit", target)
    wrong = deepcopy(p)
    wrong["grants"]["script.md"]["until"] = 1
    with pytest.raises(ValueError, match="授权"):
        pack(root, wrong, "editor", "rebuild", target)
    with pytest.raises(ValueError, match="可信原生"):
        pack(root, p, "editor", "rebuild", target)
    pack(root, p, "viewer", "watch", target)
    archive = target / "delivery.zip"
    with pytest.raises(ValueError, match="接收授权发生变化"):
        reopen(
            archive,
            sha(archive),
            "viewer",
            "watch",
            tmp_path / "changed",
            dict(p, audio_source="ace"),
        )
    with zipfile.ZipFile(archive, "a") as z:
        z.writestr("../extra", "illegal")
    with pytest.raises(ValueError, match="摘要"):
        reopen(archive, "0" * 64, "editor", "rebuild", tmp_path / "restored", p)
    with pytest.raises(ValueError, match="越权"):
        reopen(archive, sha(archive), "viewer", "watch", tmp_path / "restored", p)
    assert not (tmp_path / "restored").exists()
    (root / "mix.wav").unlink()
    with pytest.raises(ValueError, match="mix.wav"):
        pack(root, p, "editor", "rebuild", tmp_path / "incomplete")
    assert not (tmp_path / "incomplete").exists()


@TOOLS
def test_multitrack_negative(sample, tmp_path):
    r, d = sample
    src = tmp_path / "3track.mov"
    ff(
        "-i",
        r / "movie.mov",
        "-map",
        "0:v",
        "-map",
        "0:a",
        "-map",
        "0:a",
        "-map",
        "0:a",
        "-c",
        "copy",
        src,
    )
    track = d["tracks"][0]
    d["tracks"].extend([{**track, "role": "dialogue"}, {**track, "role": "music"}])
    d["dialogue_margin_db"] = 6
    track.update(channels=1, lufs=-9, dbtp=-30, pcm_sha256="f" * 64)
    q = inspect(src, d, tmp_path / "audio")
    assert set(q["issues"]) == {
        "mix/channels",
        "mix/loudness",
        "mix/true_peak",
        "mix/pcm_sha256",
        "dialogue_margin",
    }
    assert len(q["dialogue_risk"]["at_ms"]) == 20
    for role in ("music", "mix", "dialogue"):
        assert (tmp_path / "audio" / (role + ".wav")).is_file()
    with pytest.raises(ValueError, match="未使用"):
        inspect(src, d, tmp_path / "audio")
    assert (
        main(["inspect", str(src), str(tmp_path / "missing"), str(tmp_path / "n")]) == 2
    )


def test_cost_scope_and_disputes(tmp_path):
    root = tmp_path / "cost"
    root.mkdir()
    events = example()
    save(root / "cost.json", events)
    report = pack(root, grant(root), "auditor", "cost", tmp_path / "ready")
    assert report["state"] == "review"
    with zipfile.ZipFile(tmp_path / "ready" / "delivery.zip") as z:
        cost = json.loads(z.read("cost.json"))
        assert not {"people", "remote", "events"} & set(cost) and cost["net"] == 65
    events["expected"] = 100
    save(root / "cost.json", events)
    with pytest.raises(ValueError, match="核平"):
        pack(root, grant(root), "auditor", "cost", tmp_path / "disputed")
    assert not (tmp_path / "disputed").exists()


def test_extended_inline_movie_only():
    d = examples()[70]
    shot = d["shots"][0]
    movie = b"1234ftyp" + b"x" * 4_100_000
    shot["movie"] = b64(movie)
    shot["pins"]["movie"] = sha256(movie)
    sheet = json.loads(binary(shot["review"]))
    sheet["movie"] = sha256(movie)
    raw = json.dumps(sheet).encode()
    shot["review"] = b64(raw)
    shot["pins"]["review"] = sha256(raw)
    result = run(70, d)
    assert result["active"] == "draft"
    assert rebuild(binary(result["artifacts"][0]["base64"], 16_000_000))
    shot["native"] = b64(movie)
    with pytest.raises(ValueError, match="过大"):
        run(70, d)


@TOOLS
def test_recut_pins_every_unmodified_frame_and_demux(sample, tmp_path):
    from frametrace.media_next.recut import recut

    root, contract = sample
    contract["video"]["cuts"] = [0, 24]
    proof = inspect(root / "movie.mov", contract, tmp_path / "checked")
    save(root / "review.json", proof)
    ff(
        "-f",
        "lavfi",
        "-i",
        "color=red:rate=24:duration=1:size=160x90",
        "-c:v",
        "libx264",
        tmp_path / "patch.mp4",
    )
    for movie, start in [(root / "plate.mp4", 24), (tmp_path / "patch.mp4", 23)]:
        with pytest.raises(ValueError):
            recut(root, movie, start, tmp_path / "incorrect")
        assert not (tmp_path / "incorrect").exists()
    report = recut(root, tmp_path / "patch.mp4", 24, tmp_path / "new")
    assert report["pcm24"] == proof["tracks"][0]["pcm24_sha256"]
    assert report["changed"] == 24 and report["unchanged_outside"] == 24
    assert sha(root / "movie.mov") == report["source"] != report["master"]


@TOOLS
def test_rotated_playback_must_not_match(sample, tmp_path):
    root, d = sample
    ff(
        "-display_rotation",
        "90",
        "-i",
        root / "movie.mov",
        "-c",
        "copy",
        tmp_path / "rotated.mov",
    )
    with pytest.raises(ValueError, match="显示方向"):
        inspect(tmp_path / "rotated.mov", d, tmp_path / "checked")
    assert not (tmp_path / "checked").exists()
