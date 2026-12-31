"""Project/API integration; the generator boundary uses non-musical test noise."""

import base64
import hashlib
import io
import json
import random
import shutil
import sqlite3
import wave

import pytest
from fastapi.testclient import TestClient

from frametrace import score
from frametrace.app import create_app
from frametrace.film_next import examples, run
from frametrace.pipeline_registry import Registry
from frametrace.pipeline_registry.catalog import ACE, local_defaults
from frametrace.power_review.common import sha256, wave_data
from frametrace.score import runtime
from frametrace.score.__main__ import verify

JOB = {
    "prompt": "安静的工业场景背景",
    "seconds": 10,
    "seed": 21,
    "bpm": 96,
    "confirm": True,
}


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    monkeypatch.setenv("FT_ACE_HOME", str(tmp_path / "missing"))
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        pid = client.get("/api/projects").json()[0]["pid"]
        yield client, pid, f"/api/score/{pid}/1", Registry(tmp_path)


def choose(reg, pid, **extra):
    return reg.save(
        pid,
        {
            "revision": reg.view(pid)["revision"],
            "selections": {"music": [ACE]},
            **extra,
        },
    )


@pytest.fixture
def local(tmp_path, studio, monkeypatch):
    _client, pid, _url, reg = studio
    choose(reg, pid, constraints=["no_network", "no_external"])
    monkeypatch.setattr(
        runtime, "installation", lambda: runtime.Install(tmp_path, "0.2.0", ())
    )
    return studio


@pytest.fixture(scope="module")
def noise():
    rng = random.Random(30)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((2, 3, 48000, 0, "NONE", "not compressed"))
        wav.writeframes(
            b"".join(
                rng.randint(-400000, 400000).to_bytes(3, "little", signed=True)
                for _ in range(9600)
            )
            * 100
        )
    return output.getvalue()


def test_default_disabled_missing_ssd_and_local_only(studio, monkeypatch):
    client, pid, url, reg = studio
    monkeypatch.setattr(runtime, "render", lambda *a: pytest.fail("must never launch"))
    rows = [x for x in local_defaults() if x["id"] == ACE]
    assert (
        len(rows) == 1
        and rows[0]["zone"] == "machine"
        and rows[0]["steps"] == ["music"]
    )
    result = client.get(url).json()
    assert not result["ready"] and not result["selected"] and not result["tracks"]
    assert client.post(url + "/generate", json=JOB).status_code == 422
    choose(reg, pid)
    assert client.get(url).json()["selected"]
    assert "模型盘" in client.post(url + "/generate", json=JOB).json()["detail"]
    assert client.get(url[:-1] + "2").status_code == 409
    assert (
        client.post(
            url + "/generate", json=JOB, headers={"x-frametrace": "remote"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            url + "/generate",
            content='{"seed":3,"seed":4}',
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert (
        client.post(
            url + "/generate",
            content=b"x" * 8193,
            headers={"content-type": "application/json"},
        ).status_code
        == 422
    )
    assert (
        client.post(f"/api/review/{pid}/1/60", json=examples()[60]).json()["submission"]
        is False
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"seconds": 9},
        {"seconds": 181},
        {"seconds": True},
        {"seed": -1},
        {"seed": 0.2},
        {"bpm": 201},
        {"bpm": 39},
        {"lyrics": "x"},
        {"prompt": "禁止配乐"},
        {"prompt": " "},
        {"prompt": "x\n--target"},
        {"confirm": 1},
        {"confirm": False},
        {"address": "https://invalid.invalid"},
    ],
)
def test_bad_request_never_launches(local, monkeypatch, patch):
    client, _, url, _ = local
    monkeypatch.setattr(
        runtime, "render", lambda *a: pytest.fail("unexpected inference")
    )
    assert client.post(url + "/generate", json={**JOB, **patch}).status_code == 422


def test_exclusion_busy_archive(local, monkeypatch, tmp_path):
    client, pid, url, reg = local
    monkeypatch.setattr(runtime, "render", lambda *a: pytest.fail("forbidden"))
    with score.slot:
        assert client.post(url + "/generate", json=JOB).status_code == 429
    for rule in [{"constraints": ["no_music"]}, {"constraints": [], "disabled": [ACE]}]:
        choose(reg, pid, **rule)
        assert not client.get(url).json()["selected"]
        assert client.post(url + "/generate", json=JOB).status_code == 422
    with sqlite3.connect(tmp_path / "workspace.sqlite") as db:
        db.execute(
            "insert or replace into desk_archive(pid,archived) values(?,1)", (pid,)
        )
    assert client.get(url).status_code == 422


def _binding(sha):
    example = examples()[60]
    example["spec"]["seconds"] = 10
    voice = wave_data(b"\xf1\x07\x33\xf1\xd4\x04\x7e\x01" * 40000, 16000)
    example["dialogue"] = {
        "wav": base64.b64encode(voice).decode(),
        "sha256": sha256(voice),
        "ranges": [[24, 90]],
    }
    example["music"] = {
        "origin": "local",
        "sha256": sha,
        "bpm": 96,
        "offset_frame": 0,
        "duck_db": 12,
        "grant": {
            "holder": "内部测试",
            "film": True,
            "track": True,
            "stems": False,
            "sha256": sha,
        },
    }
    return example


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="local ffmpeg")
def test_preview_rights_reuse_and_revoke(local, monkeypatch, noise, tmp_path):
    client, pid, url, reg = local
    calls = []

    def render(job, install, before_launch):
        before_launch()
        calls.append(job)
        return noise

    monkeypatch.setattr(runtime, "render", render)
    meta = client.post(url + "/generate", json=JOB).json()
    assert meta.get("sha256") == sha256(noise), meta
    assert (
        not meta["submission"]
        and not meta["independent_acceptance"]
        and not meta["granted"]
    )
    assert client.post(url + "/generate", json=JOB).json()["reused"] and calls == [JOB]
    assert client.get(url).json()["tracks"] == [meta]
    track = "/track/" + meta["sha256"]
    assert client.get(url + track).content == noise
    other = client.get("/api/projects").json()[1]["pid"]
    choose(reg, other)
    assert client.get(f"/api/score/{other}/1" + track).status_code == 422
    entry = _binding(meta["sha256"])
    for key in ("film", "track", "sha256"):
        bad = _binding(meta["sha256"])
        bad["music"]["grant"][key] = False if key != "sha256" else "f" * 64
        assert client.post(url + "/mix", json=bad).status_code == 422
    wrong = _binding(meta["sha256"])
    wrong["music"]["bpm"] = 170
    assert client.post(url + "/mix", json=wrong).status_code == 422
    monkeypatch.setenv("FT_ACE_HOME", "")

    def detached():
        raise ValueError("offline")

    monkeypatch.setattr(runtime, "installation", detached)
    result = client.post(url + "/mix", json=entry)
    assert result.status_code == 200, result.text[:240]
    assert result.headers["x-score-sha256"] == sha256(result.content)
    assert float(result.headers["x-score-dbtp"]) <= -1
    receipt = json.loads(result.headers["x-score-receipt"])
    assert receipt["request_id"] == meta["request_id"]
    assert JOB["prompt"] not in json.dumps(receipt, ensure_ascii=False)
    voice = base64.b64decode(entry["dialogue"]["wav"])
    assert verify(receipt, noise, result.content, voice) == {
        "matched": True,
        "dialogue_checked": True,
        "mix_pcm_sha256": result.headers["x-score-pcm-sha256"],
        "independent_acceptance": False,
    }
    assert not verify(receipt, noise, result.content)["dialogue_checked"]
    for bad in (
        (receipt, result.content, noise, voice),
        (receipt, noise, result.content[:80], voice),
        (receipt, noise, result.content, voice[1:]),
        ({**receipt, "mix_pcm_sha256": "f" * 64}, noise, result.content),
        ({**receipt, "independent_acceptance": True}, noise, result.content),
    ):
        with pytest.raises(ValueError):
            verify(*bad)
    assert client.get(url + track).content == noise
    with sqlite3.connect(tmp_path / "workspace.sqlite") as db:
        logs = db.execute("select action,status,evidence from score_events").fetchall()
        assert logs[-1][:2] == ("mix", "preview") and JOB["prompt"] not in str(logs)
        assert json.loads(logs[-1][2])["dialogue_sha256"] == entry["dialogue"]["sha256"]
        db.execute(
            "INSERT INTO rights_log(sha,scope,pid) VALUES(?,?,?)",
            (meta["sha256"], "撤回", pid),
        )
    assert not client.get(url).json()["tracks"]
    assert client.get(url + track).status_code == 422
    assert client.post(url + "/mix", json=entry).status_code == 422


def test_inflight_config_change_drops_candidate(local, monkeypatch, noise):
    client, pid, url, reg = local

    def changed(*args):
        choose(reg, pid, constraints=["no_music"])
        return noise

    monkeypatch.setattr(runtime, "render", changed)
    monkeypatch.setattr(score, "inspect_music", lambda *_: {"sha256": sha256(noise)})
    assert client.post(url + "/generate", json=JOB).status_code == 409
    choose(reg, pid, constraints=[])
    assert client.get(url).json()["tracks"] == []


def test_long_voice_original_limit_is_scoped_to_60():
    from frametrace.power_review.common import pcm

    data = _binding("a" * 64)
    data["spec"]["seconds"] = 180
    raw = wave_data(b"\x01\x00" * 48000 * 180, 48000)
    encoded = base64.b64encode(raw).decode()
    with pytest.raises(ValueError):
        pcm(encoded)
    data["dialogue"].update(wav=encoded, sha256=sha256(raw))
    report = run(60, data)
    assert report["dialogue_check"]["samples"] == 8640000
    assert base64.b64decode(report["artifacts"][0]["base64"]) == raw


def test_command_pins_backend_and_bf16_even_for_flag_like_prompt(tmp_path):
    install = runtime.Install(tmp_path, "0.2.0", ())
    args = runtime.command(install, {**JOB, "prompt": "--bits 4; test"}, tmp_path)
    for option, expected in (
        ("--bits", "16"),
        ("--backend", "mlx"),
        ("--lm-backend", "mlx"),
        ("--lyrics", ""),
        ("--target", str(tmp_path / "models/lm")),
    ):
        assert args.count(option) == 1 and args[args.index(option) + 1] == expected
    assert "--staged" in args and args[0] == "/usr/bin/sandbox-exec"
    assert "--bits 4; test" in args[args.index("--caption") + 1]


def test_whole_bundle_pinned_and_cache_invalidated(tmp_path, monkeypatch):
    (tmp_path / "models").mkdir()
    p = tmp_path / "models/test"
    p.write_bytes(b"TEST")
    monkeypatch.setattr(
        runtime, "WEIGHTS", {"test": (4, hashlib.sha256(b"TEST").hexdigest())}
    )
    monkeypatch.setattr(
        runtime,
        "installation",
        lambda: runtime.Install(tmp_path, "0.2.0", (runtime._stamp(p),)),
    )
    assert runtime.verified(runtime.installation()) == runtime.REVISION
    p.write_bytes(b"FAIL")
    with pytest.raises(ValueError, match="权重校验"):
        runtime.verified(runtime.installation())


def test_private_legacy_binding_is_not_converted_to_local_ace(studio, tmp_path):
    client, pid, url, _ = studio
    row = {
        "id": ACE,
        "protocol": "http",
        "label": "Legacy",
        "model": "private",
        "address": "http://127.0.0.1/legacy",
        "zone": "machine",
        "steps": ["music"],
        "version": "1.0",
    }
    with sqlite3.connect(tmp_path / "pipeline-registry.sqlite") as db:
        db.execute(
            "INSERT INTO registry_catalog(revision,config) VALUES(1,?)",
            (json.dumps({"art_external": False, "custom": [row]}).encode(),),
        )
    reg = Registry(tmp_path)
    choose(reg, pid)
    found = [x for x in reg.catalog()["endpoints"] if x["id"] == ACE]
    assert len(found) == 1 and found[0]["source"] == "admin"
    assert not client.get(url).json()["selected"]
    assert client.post(url + "/generate", json=JOB).status_code == 422


def test_preflight_rejects_wrong_precision_extra_weights_and_missing_packages(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("FT_ACE_HOME", str(tmp_path))
    monkeypatch.setattr(runtime.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(runtime.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(runtime.shutil, "which", lambda name: name)
    monkeypatch.setattr(runtime.os, "access", lambda *_: True)
    samples = (
        "lm/model",
        "lm/loop/weights",
        "drafter/model",
        "dit/weights",
        "decoder/weights",
    )
    fake = {p + ".safetensors": (4, "") for p in samples}
    monkeypatch.setattr(runtime, "WEIGHTS", fake)
    for name in (
        "runtime/bin/python",
        "source/acemusic/generate.py",
        "models/lm/tokenizer.json",
        "models/dit/tokenizer/tokenizer.json",
        *[f"models/{p}" for p in fake],
        *[f"models/{p.rsplit('/', 1)[0]}/config.json" for p in samples],
    ):
        f = tmp_path / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"TEST")
    (tmp_path / "tmp").mkdir()
    (tmp_path / "source/pyproject.toml").write_text('[project]\nversion="0.2.0"')
    (tmp_path / "models/config.json").write_text(
        '{"model":"ace-music-v1-flash","components":{"lm":{"precision":"bf16"}}}'
    )
    cfg = tmp_path / "models/lm/config.json"
    cfg.write_text('{"dtype":"bfloat16","quantization":{"bits":4}}')
    with pytest.raises(ValueError, match="MLX"):
        runtime.installation()
    for package in ("mlx", "mlx_lm", "mlx_dspark"):
        (tmp_path / "runtime/lib/python3.13/site-packages" / package).mkdir(
            parents=True
        )
    with pytest.raises(ValueError, match="量化"):
        runtime.installation()
    cfg.write_text('{"dtype":"bfloat16"}')
    assert runtime.installation().root == tmp_path.resolve()
    (tmp_path / "models/lm/stale.safetensors").touch()
    with pytest.raises(ValueError, match="检查点"):
        runtime.installation()


@pytest.mark.parametrize("scenario", ["timeout", "escape", "short", "corrupt", "error"])
def test_worker_failures_do_not_accept_a_partial_track(tmp_path, monkeypatch, scenario):
    import subprocess

    stopped = []
    (tmp_path / "tmp").mkdir()
    install = runtime.Install(tmp_path, "0.2.0", ())
    monkeypatch.setattr(runtime, "verified", lambda *_: runtime.REVISION)
    monkeypatch.setenv("PRIVATE_TEST_ENV", "not-for-worker")

    class Process:
        pid = 1
        returncode = 1 if scenario == "error" else 0

        def __init__(self, cmd, **options):
            assert (
                options["start_new_session"]
                and "PRIVATE_TEST_ENV" not in options["env"]
            )
            assert options["env"]["HF_HUB_OFFLINE"] == "1"
            self.target = (
                tmp_path
                if scenario == "escape"
                else runtime.Path(cmd[cmd.index("--out") + 1]) / "session"
            )

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def wait(self):
            stopped.append("wait")

        def communicate(self, timeout):
            assert timeout == 1200
            if scenario == "timeout":
                raise subprocess.TimeoutExpired("test", 1)
            if scenario == "corrupt":
                return b"bad", None
            if scenario != "escape":
                self.target.mkdir(parents=True)
                (self.target / "music.wav").write_bytes(b"truncate")
            return json.dumps(
                {"session": str(self.target), "samples": 42}
            ).encode(), None

    monkeypatch.setattr(
        runtime.os, "killpg", lambda *args: stopped.append("stop"), raising=False
    )
    monkeypatch.setattr(runtime.subprocess, "Popen", Process)
    with pytest.raises(ValueError):
        runtime.render(JOB, install)
    assert not list((tmp_path / "tmp").iterdir())
    assert stopped == (["stop", "wait"] if scenario == "timeout" else [])


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="local av"
)
def test_69_exact_return_check_and_lossy_rejection(noise, tmp_path):
    import subprocess

    from frametrace import media_next
    from frametrace.score.mix import inspect_music

    meta = inspect_music(noise, 10)
    (tmp_path / "sound.wav").write_bytes(noise)
    task = media_next.examples()[69]
    task["contract"].update(frames=240, lufs=meta["lufs"])
    task["mix_pcm_sha256"] = meta["pcm_sha256"]
    for codec in ("copy", "aac"):
        path = tmp_path / (codec + ".mov")
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=c=gray:s=96x54:r=24:d=10",
                "-i",
                str(tmp_path / "sound.wav"),
                "-c:v",
                "mpeg4",
                "-c:a",
                codec,
                str(path),
            ],
            check=True,
        )
        task["file"] = base64.b64encode(path.read_bytes()).decode()
        report = media_next.run(69, task)
        assert report["music_reviewed"] is False
        if codec == "copy":
            assert report["mix_pcm_sha256"] == meta["pcm_sha256"]
            assert report["issues"] == []
            assert (
                "mix_pcm_sha256"
                in media_next.run(69, {**task, "mix_pcm_sha256": "0" * 64})["issues"]
            )
        else:
            assert "mix_format" in report["issues"] and report["active"] == "previous"


@pytest.mark.parametrize("fails", [True, False])
def test_background_job_resume_and_failed_worker(local, monkeypatch, noise, fails):
    import threading
    import time

    client, pid, url, _ = local
    entered = threading.Event()
    finish = threading.Event()

    def render(*_):
        entered.set()
        assert finish.wait(timeout=25)
        if fails:
            raise ValueError("模型盘已移除")
        return noise

    monkeypatch.setattr(runtime, "render", render)
    monkeypatch.setattr(
        score, "inspect_music", lambda *_: {"sha256": sha256(noise), "seconds": 10}
    )
    response = client.post(url + "/generate?background=true", json=JOB)
    assert response.status_code == 202 and entered.wait(timeout=10)
    ident = response.json()["job"]
    location = f"{url}/jobs/{ident}"
    try:
        assert client.get(url).json()["active_job"] == ident
        assert client.get(location).json()["state"] == "running"
        assert (
            client.post(url + "/generate?background=true", json=JOB).status_code == 429
        )
        assert client.get(location.replace(pid, "other")).status_code == 404
    finally:
        finish.set()
    for _ in range(100):
        result = client.get(location).json()
        if result["state"] != "running":
            break
        time.sleep(0.02)
    info = client.get(url).json()
    assert info["active_job"] is None
    if fails:
        assert result["state"] == "failed" and result["detail"] == "模型盘已移除"
        assert not info["tracks"]
    else:
        assert result["state"] == "complete" and result["track"] == info["tracks"][0]


def test_cpu_checkpoint_reader_keeps_arrays_and_metadata_untouched():
    from frametrace.score.worker import eager_reader

    events = []
    data = {"weights": object()}
    metadata = {"source": "test"}

    class MX:
        cpu = "CPU"

        @staticmethod
        def load(path, **kw):
            events.append((path, kw))
            return (data, metadata) if kw.get("return_metadata") else data

        @staticmethod
        def eval(arrays):
            events.append(("eval", arrays))

    load = eager_reader(MX)
    assert load("a.npy") is data
    assert events == [("a.npy", {})]
    arrays, meta = load("b.safetensors", return_metadata=True)
    assert arrays is data and meta is metadata
    assert events[1:] == [
        ("b.safetensors", {"return_metadata": True, "stream": "CPU"}),
        ("eval", data),
    ]
    assert load("c.safetensors") is data
    assert events[-1] == ("eval", data)


def test_disable_during_slow_disk_check_prevents_model_launch(local, monkeypatch):
    client, pid, url, reg = local

    def verify(*_):
        choose(reg, pid, constraints=["no_music"])

    monkeypatch.setattr(runtime, "verified", verify)
    monkeypatch.setattr(
        runtime, "_run", lambda *_: pytest.fail("launch after revocation")
    )
    assert client.post(url + "/generate", json=JOB).status_code == 409


def test_metal_timeout_has_actionable_status(monkeypatch, tmp_path):
    class Worker:
        returncode = 1

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def communicate(self, timeout):
            return b"", b"worker: Caused GPU Timeout Error"

    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *a, **kw: Worker())
    with pytest.raises(ValueError, match="Metal"):
        runtime._run(runtime.Install(tmp_path, "0.2.0", ()), JOB, tmp_path)
