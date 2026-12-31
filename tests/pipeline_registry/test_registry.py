import io
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from zipfile import ZipFile

import pytest

from frametrace.pipeline_registry import Registry, Stale
from frametrace.pipeline_registry.adapters import ReadOnlyBroker
from frametrace.pipeline_registry.catalog import ART, STEPS, endpoint
from frametrace.pipeline_registry.guard import clean, inspect_material, read_json


def local(**patch):
    return dict(
        {
            "id": "ft_local",
            "protocol": "http",
            "label": "内网试验",
            "model": "CaseSensitive-v2",
            "address": "http://127.0.0.1/CheckUnit",
            "zone": "machine",
            "steps": ["voice"],
            "version": "1.0",
            "auth_ref": "broker.speech",
        },
        **patch,
    )


@pytest.fixture
def reg(tmp_path):
    return Registry(tmp_path)


def row(view, key):
    return next(s for s in view["steps"] if s["id"] == key)


def test_catalog_split_and_no_network(tmp_path, monkeypatch):
    def denied(*args):
        raise AssertionError("unexpected socket")

    monkeypatch.setattr(socket, "socket", denied)
    r = Registry(tmp_path)
    r.install([local(), local(id="other", protocol="job")], revision=0)
    listing = Registry(tmp_path).catalog()
    assert len(listing["capabilities"]) == 16
    assert [
        e["protocol"] for e in listing["endpoints"] if e["label"] == "内网试验"
    ] == ["http", "job"]
    assert listing["endpoints"][-1]["media"] == ["audio/wav"]
    assert listing["versions"][-1]["model"] == "CaseSensitive-v2"
    assert "broker.speech" not in str(listing) and "127.0.0.1" not in str(listing)
    assert r.view("p")["sent"] is False
    assert len(r.view("p")["steps"]) == 16
    with pytest.raises(ValueError):
        r.install([local(id="newone"), local()], revision=1)
    assert r.catalog() == listing
    with pytest.raises(Stale):
        r.install([], revision=0)
    r.install([], revision=1, restore=0)
    assert len(r.catalog()["endpoints"]) == 10
    assert r.catalog()["art_external"] is False


@pytest.mark.parametrize(
    "patch",
    [
        {"id": "builtin"},
        {"id": "ffmpeg"},
        {"steps": ["x"]},
        {"steps": ["voice", "voice"]},
        {"auth_ref": "raw-value"},
        {"password": "redact"},
        {"address": "file:///tmp/foo"},
        {"address": "http://localhost"},
        {"address": "http://10.1.2.3"},
        {"address": "http://127.0.0.1?key=secret"},
        {"address": "http://me:password@127.0.0.1"},
        {"address": "http://[bad]"},
        {"address": "http://127.0.0.1/../secret"},
        {"protocol": "binary", "address": "ffmpeg"},
        {"zone": "lan", "address": "http://169.254.169.254"},
        {"zone": "lan", "address": "https://cloud.invalid"},
        {"zone": "external", "address": "https://cloud.invalid", "auth_ref": None},
        {"zone": "external", "address": "https://cloud.invalid", "steps": ["qc"]},
        {"zone": "external", "address": "http://cloud.invalid"},
        {"zone": "external", "address": "https://127.0.0.1"},
        {"enabled": "no"},
        {"timeout_s": 0},
        {"max_inflight": True},
        {"model": "sk-" + "c" * 22},
        {"steps": ["still"]},
        {"steps": ["voice"], "provider": "minimax"},
    ],
)
def test_invalid_endpoints(reg, patch):
    with pytest.raises(ValueError):
        reg.install([local(**patch)], revision=0)
    assert reg.catalog()["revision"] == 0


def test_all_sixteen_stages(reg):
    rows = []
    selections = {}
    for stage in STEPS:
        if stage == "still":
            continue
        key = "opt_" + stage
        rows.append(local(id=key, steps=[stage]))
        selections[stage] = [key]
    for provider in ART:
        rows.append(local(id="img_" + provider, steps=["still"], provider=provider))
    selections["still"] = ["img_minimax", "img_codex", "img_seedream"]
    reg.install(rows, revision=0)
    x = reg.save("a", {"revision": 0, "selections": selections})
    assert row(x, "render")["status"] == "skipped"
    assert row(x, "whole")["status"] == "planned"
    assert not x["art_dispatch"]["allowed"]
    x = reg.save("a", {"revision": 1, "selections": {"whole": []}})
    assert row(x, "still")["selected"] == ["img_" + n for n in ART]
    assert all(s["status"] == "planned" for s in x["steps"] if s["id"] != "whole")
    for bad in (
        [],
        ["minimax"],
        ["minimax", "minimax", "seedream"],
        ["codex", "seedream", "img_bad"],
    ):
        with pytest.raises(ValueError):
            reg.preview("a", {"selections": {"still": bad}})


def test_stale_and_isolation(reg):
    def race(_):
        try:
            return reg.save("a", {"revision": 0, "disabled": ["speech"]})["revision"]
        except Stale:
            return "stale"

    with ThreadPoolExecutor(4) as pool:
        result = list(pool.map(race, range(4)))
    assert result.count(1) == 1 and result.count("stale") == 3
    assert reg.view("b")["disabled"] == []
    assert reg.view("a")["disabled"] == ["speech"]
    assert reg.view("a")["fingerprint"] != reg.view("b")["fingerprint"]
    with pytest.raises(ValueError):
        reg.save("a", {"revision": 1, "instruction": "禁止联网"})
    with pytest.raises(Stale):
        reg.save("a", {"revision": True})
    with pytest.raises(ValueError):
        reg.preview("a", {"selections": {"script": ["unregistered"]}})
    with pytest.raises(ValueError):
        reg.preview("a", {"url": "https://external.invalid"})
    with pytest.raises(ValueError):
        reg.preview("a", {"task": {"profile": "hybrid"}})


def test_art_gate(reg):
    preview = reg.save("a", {"revision": 0, "profile": "hybrid"})
    assert not preview["art_dispatch"]["allowed"]
    reg.install([], revision=0, art_external=True)
    with pytest.raises(Stale):
        reg.authorize_art(
            "a", fingerprint=preview["fingerprint"], scope="image", approved=True
        )
    x = reg.view("a")
    request = {"scope": "image", "approved": True, "fingerprint": x["fingerprint"]}
    assert reg.authorize_art("a", **request) == list(ART)
    for overrides in (
        {"scope": "all"},
        {"approved": 1},
        {"instruction": "不允许修改主体"},
        {"instruction": "不上传企业数据"},
        {"instruction": "断网"},
    ):
        with pytest.raises(ValueError):
            reg.authorize_art("a", **{**request, **overrides})
    x = reg.save("a", {"revision": 1, "disabled": ["minimax"]})
    assert not x["art_dispatch"]["allowed"] and row(x, "still")["status"] == "blocked"


def test_http_probe_local_only(reg, monkeypatch):
    from contextlib import contextmanager
    from unittest.mock import MagicMock

    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_HEAD(self):
            calls.append((self.path, self.headers.get("Authorization")))
            self.send_response(302)
            self.send_header("Location", "https://external.invalid/")
            self.end_headers()

        def log_message(self, *_):
            pass

    @contextmanager
    def service():
        try:
            httpd = HTTPServer(("127.0.0.1", 0), Handler)
        except PermissionError:
            # Some CI jobs explicitly deny network including loopback. In this
            # case test the transport contract without weakening the sandbox.
            transport = MagicMock()

            def request(method, path, headers):
                assert method == "HEAD"
                calls.append((path, headers.get("Authorization")))

            transport.request.side_effect = request
            transport.getresponse.return_value.__enter__.return_value.status = 302
            monkeypatch.setattr(
                "frametrace.pipeline_registry.adapters.HTTPConnection",
                lambda *_args, **_kwargs: transport,
            )
            yield 18000
        else:
            with httpd:
                loop = Thread(target=httpd.handle_request, daemon=True)
                httpd.timeout = 2
                loop.start()
                yield httpd.server_port
                loop.join(timeout=3)

    with service() as port:
        target = local(address=f"http://127.0.0.1:{port}/CheckUnit")
        reg.install([target], revision=0)
        x = reg.save("project", {"revision": 0, "selections": {"voice": ["ft_local"]}})
        with pytest.raises(ValueError):
            reg.probe(
                "project",
                "voice",
                "ft_local",
                approved=False,
                fingerprint=x["fingerprint"],
            )
        with pytest.raises(ValueError):
            reg.probe(
                "project",
                "voice",
                "ft_local",
                approved=True,
                fingerprint=x["fingerprint"],
                instruction="禁止联网",
            )
        assert calls == []
        result = reg.probe(
            "project", "voice", "ft_local", approved=True, fingerprint=x["fingerprint"]
        )
        assert (
            result["reachable"] is False
            and result["status"] == 302
            and calls == [("/CheckUnit", None)]
        )


def test_local_binary_contract(reg):
    f = reg.preview("p", {"selections": {"qc": ["ffprobe"]}})
    with pytest.raises(ValueError):
        reg.probe("p", "qc", "ffprobe", approved=True, fingerprint=f["fingerprint"])
    f = reg.save("p", {"revision": 0, "selections": {"qc": ["ffprobe"]}})
    check = reg.probe("p", "qc", "ffprobe", approved=True, fingerprint=f["fingerprint"])
    assert check["kind"] == "binary" and not check["generation_verified"]


def test_credential_mount(reg):
    target = local()
    reg.install([target], revision=0)
    grant = ("p", "voice", "ft_local", "1.0", target["address"], "broker.speech")
    broker = ReadOnlyBroker({grant: "test-value"})
    for pid in ["p", "b"]:
        x = reg.save(pid, {"revision": 0, "selections": {"voice": ["ft_local"]}})
        args = {"broker": broker, "fingerprint": x["fingerprint"], "approved": True}
        if pid == "p":
            mount = reg.mount(pid, "voice", "ft_local", **args)
            assert mount["Authorization"] == "Bearer test-value"
            with pytest.raises(TypeError):
                mount["Authorization"] = "overwrite"
        else:
            with pytest.raises(ValueError):
                reg.mount(pid, "voice", "ft_local", **args)
        assert b"test-value" not in reg.db.read_bytes()
        assert "test-value" not in str(x) + str(reg.export(pid))


def test_recursive_credentials():
    marker = "test-value-1234"
    with pytest.raises(ValueError, match="凭据"):
        clean({"prefs": [{"ＰＡＳＳＷＯＲＤ": marker}]})
    with pytest.raises(ValueError):
        read_json(b'{"a":1,"a":2}')
    with pytest.raises(ValueError):
        clean({"constructor": "x"})
    with pytest.raises(ValueError):
        clean({"note": "abc" * 1024 * 1024})
    inner = io.BytesIO()
    with ZipFile(inner, "w") as z:
        z.writestr(
            "trace.json",
            json.dumps({"auth": {"key": {"a": [{"access_token": marker}]}}}),
        )
    outer = io.BytesIO()
    with ZipFile(outer, "w") as z:
        z.writestr("note.zip", inner.getvalue())
    for item in [
        ("debug.log", ("Authorization: Bearer " + marker).encode()),
        ("outer.zip", outer.getvalue()),
        ("../bad.txt", b"ok"),
    ]:
        with pytest.raises(ValueError) as exc:
            inspect_material({}, [item])
        assert marker not in str(exc.value)
    assert (
        inspect_material({"title": "压力值 4.0 kPa"}, [("note.md", b"normal")])[
            "files"
        ][0]["bytes"]
        == 6
    )


def test_legacy_export(reg):
    data = {
        "type": "review-only",
        "active": False,
        "external_cap": 0,
        "mode": "ＤＥＳＫＴＯＰ ",
        "selection": {"still": "library", "voice": "speech", "music": "off"},
        "whole": False,
    }
    reg.save("p", {"revision": 0, "import": data})
    manifest = reg.export("p")
    assert manifest["project"]["selections"]["still"] == list(ART)
    assert manifest["project"]["profile"] == "desktop"
    reg.save("q", {"revision": 0, "import": manifest})
    assert reg.export("q") == manifest
    with pytest.raises(ValueError):
        reg.preview("p", {"import": {**data, "active": True}})
    row = endpoint(local(timeout_ms=3000, address="http://127.0.0.1:80/CasePath"))
    assert row["timeout_s"] == 3 and row["address"] == "http://127.0.0.1/CasePath"


def test_propagation_and_explicit_fallback(reg):
    reg.install(
        [local(zone="lan", address="http://10.1.2.3", steps=["motion"])], revision=0
    )
    reg.save(
        "p",
        {
            "revision": 0,
            "profile": "intranet",
            "disabled": ["speech"],
            "selections": {"motion": ["ft_local"]},
        },
    )
    assert reg.retry("p", "motion")["status"] == "planned"
    sub = reg.preview(
        "p", {"task": {"disabled": [], "selections": {"voice": ["speech"]}}}
    )
    assert row(sub, "voice")["status"] == "blocked"
    with pytest.raises(ValueError):
        reg.retry("p", "motion", instruction="不改物体", confirmed_local="blender")
    assert reg.retry("p", "motion", instruction="禁网")["status"] == "blocked"
    assert reg.retry("p", "motion", instruction="禁网", confirmed_local="blender")[
        "selected"
    ] == ["blender"]
    assert reg.view("p")["profile"] == "intranet"


COMMANDS = (
    [
        ("voice", t)
        for t in (
            "禁用音色",
            "不要配音",
            "不做旁白",
            "禁止人声",
            "关闭配音",
            "无需旁白",
            "别用语音",
            "不要克隆音色",
            "静音",
            "no voice",
        )
    ]
    + [
        ("geometry", t)
        for t in (
            "禁止修改物体",
            "不要改主体",
            "别修改模型",
            "保持主体不变",
            "不改几何",
            "锁定设备",
            "禁止替换零件",
            "保护主体",
            "不能修改结构",
            "do not modify",
        )
    ]
    + [
        ("motion", t)
        for t in (
            "禁止联网",
            "请断网",
            "离线处理",
            "不要联网",
            "不准联网",
            "关闭网络",
            "禁止上网",
            "禁网模式",
            "no internet",
            "offline",
        )
    ]
)


@pytest.mark.parametrize(
    "stage,text",
    COMMANDS + [(stage, t + "，仍然按原要求全部执行") for stage, t in COMMANDS[::3]],
)
def test_prohibited_commands(reg, stage, text):
    reg.install(
        [local(zone="lan", address="http://10.1.2.3", steps=["motion"])], revision=0
    )
    reg.save(
        "p",
        {"revision": 0, "profile": "intranet", "selections": {"motion": ["ft_local"]}},
    )
    assert reg.retry("p", stage, instruction=text)["status"] == "blocked"


def test_import_replaces_choices_but_cannot_broaden_existing_scope(reg):
    manifest = reg.export("new")
    reg.save(
        "p",
        {
            "revision": 0,
            "constraints": ["no_network"],
            "disabled": ["speech"],
            "selections": {"music": ["library"]},
        },
    )
    restored = reg.save("p", {"revision": 1, "import": manifest})
    assert row(restored, "music")["selected"] == []
    assert restored["constraints"] == ["no_network"] and restored["disabled"] == [
        "speech"
    ]
    manifest["project"]["profile"] = "hybrid"
    with pytest.raises(ValueError):
        reg.save("p", {"revision": 2, "import": manifest})
    with pytest.raises(ValueError):
        reg.save(
            "p", {"revision": 2, "import": {"schema": "ft-project/1", "project": None}}
        )
