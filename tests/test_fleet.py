"""Real TLS transport, temporary local OAuth responder and two worker processes on one host."""

import base64
import datetime as dt
import ipaddress
import json
import os
import secrets
import socket
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

from frametrace.enterprise8 import collab as c
from frametrace.enterprise8 import fleet, identity, runner, split, team
from frametrace.projects import extract, sample
from frametrace.studio_ops import x511


def write(path, data):
    with os.fdopen(
        os.open(path, os.O_TRUNC | os.O_CREAT | os.O_WRONLY, 0o600), "wb"
    ) as f:
        f.write(data if isinstance(data, bytes) else data.encode())


def pki(root):
    now = dt.datetime.now(dt.UTC)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Fleet test root")])
    signing = ec.generate_private_key(ec.SECP256R1())
    pem = serialization.Encoding.PEM

    def generate(name, server=False, ca=False):
        key = signing if ca else ec.generate_private_key(ec.SECP256R1())
        subject = (
            ca_name
            if ca
            else x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
        )
        builder = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(ca_name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(minutes=1))
            .not_valid_after(now + dt.timedelta(hours=1))
            .add_extension(
                x509.BasicConstraints(ca=ca, path_length=0 if ca else None),
                critical=True,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(
                    signing.public_key()
                ),
                critical=False,
            )
            .add_extension(
                x509.KeyUsage(True, False, False, False, False, ca, ca, False, False),
                critical=True,
            )
        )
        if not ca:
            builder = builder.add_extension(
                x509.ExtendedKeyUsage(
                    [
                        ExtendedKeyUsageOID.SERVER_AUTH
                        if server
                        else ExtendedKeyUsageOID.CLIENT_AUTH
                    ]
                ),
                False,
            )
            if server:
                builder = builder.add_extension(
                    x509.SubjectAlternativeName(
                        [x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]
                    ),
                    False,
                )
        cert = builder.sign(signing, hashes.SHA256())
        write(root / (name + ".crt"), cert.public_bytes(pem))
        if not ca:
            write(
                root / (name + ".key"),
                key.private_bytes(
                    pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
                ),
            )
        return identity.thumb(cert.public_bytes(serialization.Encoding.DER))

    generate("ca", ca=True)
    generate("server", server=True)
    return generate


@contextmanager
def issuer(root, secret):
    tokens = {}
    queries = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            expected = base64.b64encode(("gateway:" + secret).encode()).decode()
            if (
                self.path != "/inspect"
                or self.headers.get("Authorization") != "Basic " + expected
            ):
                self.send_error(401)
                return
            form = urllib.parse.parse_qs(
                self.rfile.read(int(self.headers["content-length"])).decode()
            )
            assert form["token_type_hint"] == ["access_token"]
            token = form["token"][0]
            queries.append(time.monotonic())
            record = tokens.get(token, {"active": False})
            if record.get("unavailable"):
                self.send_error(503)
                return
            data = json.dumps(record).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(root / "server.crt", root / "server.key")
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield "https://127.0.0.1:" + str(server.server_port), tokens, queries
        finally:
            server.shutdown()
            thread.join(timeout=3)


MODULE = [sys.executable, "-m", "frametrace.enterprise8.fleet"]


@contextmanager
def coordinator(root, ws, port):
    p = subprocess.Popen(
        [
            *MODULE,
            "serve",
            ws,
            "--provider",
            root / "provider.json",
            "--port",
            str(port),
            "--cert",
            root / "server.crt",
            "--key",
            root / "server.key",
            "--ca",
            root / "ca.crt",
        ]
    )
    try:
        for _ in range(120):
            if p.poll() is not None:
                raise RuntimeError("server exited")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise TimeoutError("service start")
        yield
    finally:
        if p.poll() is None:
            p.terminate()
            p.wait(15)


def drill(root, out):
    generate = pki(root)
    ws = root / "workspace"
    ws.mkdir()
    store_path = ws / "workspace.sqlite"
    film = extract("分布式镜头", ["渲染第一镜。", "渲染第二镜。"])
    film.voice = False
    for n, shot in enumerate(film.shots):
        shot.window = 72 + n * 9
    with sqlite3.connect(store_path) as db:
        db.execute(
            "create table revision(pid text,v int,body text,reason text,primary key(pid,v))"
        )
        for pid, project in (("cad", sample("flange")), ("film", film)):
            db.execute(
                "insert into revision values(?,1,?,'seed')",
                (pid, project.model_dump_json()),
            )
    store = runner.Directory(ws)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = "https://127.0.0.1:" + str(port)
    report = {
        "devices": 1,
        "loopback": True,
        "issuer": "ephemeral RFC 7662 responder",
        "physical_machines_verified": False,
        "enterprise_login_verified": False,
        "blocked": [],
    }
    secret = secrets.token_hex(16)
    write(root / "gateway.secret", secret)
    with issuer(root, secret) as (iss, tokens, queries):
        entries = {}
        rules = []
        policy = root / "policy.json"
        provider = {
            "issuer": iss,
            "introspection": iss + "/inspect",
            "audience": "studio",
            "client_id": "gateway",
            "secret_file": str(root / "gateway.secret"),
            "ca": str(root / "ca.crt"),
            "policy": str(policy),
        }
        write(root / "provider.json", json.dumps(provider))
        for name, role in (
            ("maker", "maker"),
            ("review", "review"),
            ("artist", "review"),
            ("owner", "owner"),
            ("node1", "worker"),
            ("node2", "worker"),
            ("other-maker", "maker"),
            ("other-review", "review"),
            ("other-owner", "owner"),
        ):
            thumb = generate(name)
            access = secrets.token_urlsafe(24)
            write(root / (name + ".token"), access)
            review_scope = (
                ("appearance" if name == "artist" else "engineering")
                if role == "review"
                else None
            )
            info = {
                "active": True,
                "iss": iss,
                "sub": "id-" + name,
                "client_id": "app",
                "scope": "ft:"
                + role
                + ((" ft:" + review_scope) if review_scope else ""),
                "exp": c.now() + 900,
                "aud": ["studio"],
                "cnf": {"x5t#S256": thumb},
            }
            tokens[access] = info
            entries[name] = info
            for pid in ("cad", "film"):
                rules.append(
                    {
                        "tenant": "Other" if name.startswith("other-") else "Studio",
                        "pid": pid,
                        "name": name,
                        "role": role,
                        "review_scope": review_scope,
                        "cert": thumb,
                        "client_id": "app",
                        "sub": info["sub"],
                        "until": c.now() + 3600,
                    }
                )

        def update(new):
            write(root / "swap.json", json.dumps({"bindings": new}))
            os.replace(root / "swap.json", policy)

        update(rules)

        def client(name, pid="cad", tenant="Studio", token=None):
            return fleet.Client(
                url,
                (tenant, pid, 1),
                root / "ca.crt",
                root / (name + ".crt"),
                root / (name + ".key"),
                root / ((token or name) + ".token"),
            )

        def execute(name, pid, job):
            result = subprocess.run(
                [
                    *MODULE,
                    "worker",
                    "Studio",
                    pid,
                    "1",
                    "--url",
                    url,
                    "--ca",
                    root / "ca.crt",
                    "--cert",
                    root / (name + ".crt"),
                    "--key",
                    root / (name + ".key"),
                    "--token",
                    root / (name + ".token"),
                    "--job",
                    job,
                ],
                stdout=subprocess.PIPE,
                text=True,
                check=True,
                timeout=120,
            )
            return json.loads(result.stdout)

        def deny(label, status, fn):
            with pytest.raises(fleet.ResponseError) as error:
                fn()
            assert error.value.status == status, label
            report["blocked"].append(label)

        a, b = client("node1"), client("node2")
        maker, review, owner = [client(n) for n in ("maker", "review", "owner")]
        with coordinator(root, ws, port):
            assert maker.call("/state")["member"] == "maker"
            deny("worker cannot inspect", 403, lambda: a.call("/state"))
            deny("worker cannot queue", 403, lambda: b.cmd("queue", job="bad"))
            deny("claim needs worker", 403, lambda: maker.cmd("claim"))
            deny(
                "review cannot edit",
                403,
                lambda: review.cmd("edit", base=0, changes={"x": "a"}),
            )
            deny(
                "managed role cannot invite",
                403,
                lambda: owner.cmd("invite", role="maker", name="extra"),
            )
            deny("no old invite endpoint", 404, lambda: maker.call("/accept", {}))
            deny(
                "wrong team",
                403,
                lambda: client("maker", tenant="Other").call("/state"),
            )
            for org, prefix, other in (
                ("Studio", "", "Other"),
                ("Other", "other-", "Studio"),
            ):
                for role in ("owner", "review", "maker"):
                    name = prefix + role
                    current = client(name, tenant=org)
                    assert current.call("/state")["role"] == role
                    deny(
                        org + " " + role + " cross tenant",
                        403,
                        lambda name=name, other=other: client(name, tenant=other).call(
                            "/state"
                        ),
                    )
                    deny(
                        org + " " + role + " escalation",
                        403,
                        lambda current=current, role=role: (
                            current.cmd("claim")
                            if role == "maker"
                            else current.cmd("queue", job="forbidden")
                        ),
                    )
            deny(
                "wrong token on valid certificate",
                401,
                lambda: client("maker", token="node1").call("/state"),
            )
            without_cert = client("maker")
            without_cert.context = ssl.create_default_context(cafile=root / "ca.crt")
            with pytest.raises((OSError, fleet.http.client.HTTPException)):
                without_cert.call("/state")
            report["blocked"].append("no peer certificate")
            for k, bad in (
                ("active", False),
                ("iss", "bad"),
                ("aud", "bad"),
                ("scope", "ft:owner"),
                ("client_id", "bad"),
                ("sub", "bad"),
                ("exp", c.now() - 1),
                ("cnf", {}),
                ("nbf", c.now() + 3600),
            ):
                info = entries["maker"]
                previous = info.get(k)
                info[k] = bad
                deny("claim " + k, 401, lambda: maker.call("/state"))
                if previous is None:
                    del info[k]
                else:
                    info[k] = previous
            entries["maker"]["unavailable"] = True
            deny(
                "identity provider offline",
                503,
                lambda: maker.cmd("edit", base=0, changes={"a": "b"}),
            )
            del entries["maker"]["unavailable"]
            assert maker.call("/state")["version"] == 0
            maker.cmd("edit", base=0, changes={"shot": "draft"})
            conflict = owner.cmd("edit", base=0, changes={"shot": "other"})
            assert conflict["conflict"]
            owner.cmd(
                "merge", base=1, branch=conflict["branch"], resolve={"shot": "theirs"}
            )
            assert maker.call("/state")["document"] == {"shot": "other"}
            report["independent_conflict_branch_merged"] = True
            maker.cmd("queue", job="obsolete")
            assert not client("other-maker", tenant="Other").call("/state")["jobs"]
            lease = a.cmd("claim", job="obsolete")
            auth = {k: lease[k] for k in ("job", "version", "lease")}
            update([r for r in rules if r["name"] != "node1"])
            deny("binding removed", 403, lambda: a.cmd("renew", **auth))
            second = b.cmd("claim", job="obsolete")
            assert second["version"] > lease["version"]
            update(rules)
            deny("stale lease", 409, lambda: a.cmd("renew", **auth))
            owner.cmd("cancel", job="obsolete", version=second["version"])
            maker.cmd("queue", job="final")
            report["cad"] = execute("node1", "cad", "final")
            deny(
                "worker cannot retrieve outputs",
                403,
                lambda: a.call("/jobs/final/media"),
            )
            body = maker.call("/jobs/final/media")
            assert c.sha(body) == report["cad"]["sha"]
            (out / "model.step").write_bytes(body)
            reference = {
                "job": "final",
                "sha": report["cad"]["sha"],
                "reference": "drill",
            }
            artist = client("artist")
            deny(
                "wrong review responsibility",
                403,
                lambda: review.cmd(
                    "attest", version=3, scope="appearance", **reference
                ),
            )
            review.cmd("attest", version=3, scope="engineering", **reference)
            signed = artist.cmd("attest", version=4, scope="appearance", **reference)
            assert signed["state"] == "signed"
            deny(
                "no online manufacturing permit",
                403,
                lambda: owner.cmd(
                    "attest", version=5, scope="manufacturing", **reference
                ),
            )
            report["separate_approvers"] = True
            update([r for r in rules if r["name"] != "artist"])
            deny(
                "removed approver blocks signed return",
                403,
                lambda: maker.call("/jobs/final/media"),
            )
            update(rules)
            artist.call("/state")
            assert c.sha(maker.call("/jobs/final/media")) == report["cad"]["sha"]
            maker.cmd("queue", job="recover")
            claim = a.cmd("claim", job="recover")
            commit = f"/jobs/recover/commit?version={claim['version']}"
            headers = {
                "x-lease": claim["lease"],
                "Content-Type": "application/octet-stream",
            }
            # Deliberately discard the first successful response.
            a.call(commit, body, **headers)
        with coordinator(root, ws, port):
            assert a.call(commit, body, **headers)["replayed"]
            deny(
                "replay by another worker", 409, lambda: b.call(commit, body, **headers)
            )
            deny("changed return", 409, lambda: a.call(commit, body + b"x", **headers))
            report["lost_ack_recovered"] = True
            maker.cmd("queue", job="auth-race")
            new = a.cmd("claim", job="auth-race")
            prior = entries["node1"].copy()

            # Make identity valid at upload start and revoke before the second guard.
            class RevokedOnRead(dict):
                def get(self, k, default=None):
                    if k == "unavailable":
                        tokens[(root / "node1.token").read_text()] = {"active": False}
                    return super().get(k, default)

            tokens[(root / "node1.token").read_text()] = RevokedOnRead(prior)
            deny(
                "revoked during STEP verification",
                401,
                lambda: a.call(
                    f"/jobs/auth-race/commit?version={new['version']}",
                    body,
                    **{
                        "x-lease": new["lease"],
                        "Content-Type": "application/octet-stream",
                    },
                ),
            )
            assert (
                next(
                    x for x in maker.call("/state")["jobs"] if x["job"] == "auth-race"
                )["state"]
                == "running"
            )
            tokens[(root / "node1.token").read_text()] = prior
            owner.cmd("cancel", job="auth-race", version=new["version"])
            film_user = client("maker", "film")
            batch = film_user.cmd("split", batch="lesson")
            assert len(batch["jobs"]) == 2
            with pytest.raises(ValueError):
                split.join(film_user, "lesson", out / "early.mp4")
            with ThreadPoolExecutor(2) as pool:
                jobs = [
                    pool.submit(execute, "node" + str(i), "film", j)
                    for i, j in enumerate(batch["jobs"], 1)
                ]
                report["segments"] = [r.result() for r in jobs]
            report["joined"] = split.join(film_user, "lesson", out / "lesson.mp4")
            assert (
                report["joined"]["credentials"] == 2
                and report["joined"]["frames"] == 153
            )
            assert len({a["worker"] for a in report["segments"]}) == 2
            context = SimpleNamespace(pid="film", v=1, store=store, out=out)
            receipt = x511.run(context, {"tenant": "Studio", "batch": "lesson"})
            assert (
                receipt["data"]["verified"] == 2 and receipt["data"]["credentials"] == 2
            )
            report["verified"] = receipt["data"]["verified"]
            evidence = json.loads((out / "node-receipts.json").read_bytes())
            devices = {
                "nodes": {
                    row["certificate"]: f"fixture-{i}"
                    for i, row in enumerate(evidence["items"])
                }
            }
            with pytest.raises(ValueError):
                x511.validate_delivery(context, evidence, devices)
            for row in evidence["items"]:
                row["loopback"] = 0
            with pytest.raises(ValueError):
                x511.validate_delivery(context, evidence, devices)
            report["physical_claim_blocked"] = True
            with store.tx() as db:
                with pytest.raises(ValueError):
                    team.provision(db, "film", "Studio", "local", "owner")
                db.execute(
                    "update team86_objects set body=? where pid='film'", (b"corrupt",)
                )
            context.out = root
            assert (
                x511.run(context, {"tenant": "Studio", "batch": "lesson"})["data"][
                    "verified"
                ]
                == 0
            )
            report["blocked"].append("modified stored output")
            with pytest.raises(fleet.ResponseError):
                split.join(film_user, "lesson", out / "bad.mp4")
        from frametrace.media import render

        reference = root / "reference"
        render(film.model_dump(), reference, root / "cache")

        def frames(path):
            listing = subprocess.check_output(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-v",
                    "error",
                    "-i",
                    str(path),
                    "-an",
                    "-pix_fmt",
                    "yuv420p",
                    "-f",
                    "framehash",
                    "-hash",
                    "sha256",
                    "-",
                ],
                timeout=90,
            )
            return [row for row in listing.splitlines() if not row.startswith(b"#")]

        expected, actual = frames(reference / "movie.mp4"), frames(out / "lesson.mp4")
        assert len(expected) == 153 and expected == actual
        report["reference_equal_frames"] = len(actual)
        report["decoded_frame_table_sha256"] = c.sha(b"\n".join(actual))
        report["introspections"] = len(queries)
        data = store_path.read_bytes()
        assert (
            all(k.encode() not in data for k in tokens) and secret.encode() not in data
        )
    return report


def test_fleet(tmp_path):
    out = tmp_path / "outputs"
    out.mkdir()
    drill(tmp_path, out)


if __name__ == "__main__":
    target = Path(sys.argv[1])
    target.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as temp:
        print(json.dumps(drill(Path(temp), target), indent=2))
