"""Dedicated, opt-in mTLS coordinator and headless network clients."""

import argparse
import http.client
import ipaddress
import json
import ssl
import time
import urllib.parse
from pathlib import Path

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from ..platform_next import isolated
from ..production import compact, need
from . import runner, split
from .collab import scope
from .identity import Provider, https, private_file, thumb


class TLSProtocol(H11Protocol):
    """Take identity from the transport only. Never read identity headers."""

    def connection_made(self, transport):
        peer = transport.get_extra_info("ssl_object")
        if not peer or not peer.getpeercert(binary_form=True):
            transport.close()
            return
        certificate = peer.getpeercert(binary_form=True)
        expiration = ssl.cert_time_to_seconds(peer.getpeercert()["notAfter"])
        loopback = ipaddress.ip_address(
            transport.get_extra_info("peername")[0]
        ).is_loopback
        # Never mutate the shared ASGI state. Only this connection has these values.
        self.app_state = {
            **self.app_state,
            "peer_cert": (thumb(certificate), expiration, loopback),
        }
        super().connection_made(transport)


def serve(args):
    host = ipaddress.IPv4Address(args.bind)
    need(
        host.is_loopback
        or (
            args.allow_lan
            and any(
                host in ipaddress.ip_network(net)
                for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
            )
        ),
        "仅限回环或显式启用的内网单一地址",
    )
    need(
        args.hostname and "*" not in args.hostname and "/" not in args.hostname,
        "请指定专用域名",
    )
    directory = runner.Directory(args.workspace)
    policy = Provider.model_validate_json(private_file(args.provider))
    for path in (
        args.provider,
        args.key,
        Path(policy.secret_file),
        Path(policy.policy),
    ):
        need(
            not path.resolve(strict=True).is_relative_to(directory.root),
            "私密材料必须保存在工作区之外",
        )
    private_file(args.key)
    private_file(Path(policy.secret_file), 4096)
    policy.rules()
    app = isolated(directory, authority=policy, hostname=args.hostname)
    uvicorn.run(
        app,
        host=str(host),
        port=args.port,
        http=TLSProtocol,
        ws="none",
        ssl_cert_reqs=ssl.CERT_REQUIRED,
        ssl_ca_certs=str(args.ca),
        ssl_certfile=str(args.cert),
        ssl_keyfile=str(args.key),
        access_log=False,
        proxy_headers=False,
        server_header=False,
        limit_concurrency=32,
        timeout_keep_alive=3,
        log_level="warning",
    )


class ResponseError(ValueError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"调度服务返回 HTTP {status}")


class Client:
    def __init__(self, url, key, ca, cert, private, token):
        self.endpoint = https(url, origin=True)
        self.prefix = "/api/team/" + "/".join(
            urllib.parse.quote(str(k), safe="") for k in scope(*key)
        )
        self.context = ssl.create_default_context(cafile=ca)
        private_file(private)
        self.context.load_cert_chain(cert, private)
        self.token = token

    def request(self, path, body, headers):
        token = private_file(self.token, 8200).decode("ascii").strip()
        need(token and not any(char.isspace() for char in token), "令牌格式不符")
        conn = http.client.HTTPSConnection(
            self.endpoint.hostname, self.endpoint.port, context=self.context, timeout=90
        )
        try:
            conn.request(
                "GET" if body is None else "POST",
                self.prefix + path,
                body=body,
                headers={
                    **headers,
                    "Authorization": "Bearer " + token,
                    "X-FrameTrace": "fleet",
                },
            )
            result = conn.getresponse()
            if result.status != 200:
                raise ResponseError(result.status)
            data = result.read(24 * 1024**2 + 1)
            need(len(data) <= 24 * 1024**2, "响应超出上限")
            if result.headers.get_content_type() == "application/json":
                return json.loads(data)
            return data
        finally:
            conn.close()

    def call(self, path, body=None, **headers):
        # Do not replay a lost claim. Its lease will expire automatically.
        retry = body is None or (
            isinstance(body, dict)
            and (
                body.get("action") == "renew"
                or (body.get("action") in ("queue", "note") and body.get("request"))
            )
        )
        if isinstance(body, dict):
            body = compact(body).encode()
            headers["Content-Type"] = "application/json"
        if path.startswith("/jobs/") and "/commit?" in path:
            retry = True
        for attempt in range(3):
            try:
                return self.request(path, body, headers)
            except (ssl.SSLError, FileNotFoundError, PermissionError):
                raise
            except (http.client.HTTPException, OSError, ResponseError) as error:
                if (
                    not retry
                    or attempt == 2
                    or (
                        isinstance(error, ResponseError)
                        and error.status not in (502, 503, 504)
                    )
                ):
                    raise
                time.sleep(0.5 * 2**attempt)

    def cmd(self, action, **kwargs):
        return self.call("/command", dict(action=action, **kwargs))


def main():
    parser = argparse.ArgumentParser(description="企业节点 · 独立双向 TLS 服务")
    sub = parser.add_subparsers(dest="mode", required=True)
    thumbprint = sub.add_parser("thumb")
    thumbprint.add_argument("certificate", type=Path)
    common = argparse.ArgumentParser(add_help=False)
    for field in ("ca", "cert", "key"):
        common.add_argument("--" + field, type=Path, required=True)
    server = sub.add_parser("serve", parents=[common])
    server.add_argument("workspace", type=Path)
    server.add_argument("--provider", type=Path, required=True)
    server.add_argument("--hostname", default="127.0.0.1")
    server.add_argument("--bind", default="127.0.0.1")
    server.add_argument("--allow-lan", action="store_true")
    server.add_argument("--port", type=int, default=8952)
    remote = argparse.ArgumentParser(add_help=False, parents=[common])
    remote.add_argument("tenant")
    remote.add_argument("pid")
    remote.add_argument("rev", type=int)
    remote.add_argument("--url", default="https://127.0.0.1:8952")
    remote.add_argument("--token", type=Path, required=True)
    sub.add_parser("state", parents=[remote]).add_argument(
        "--cursor", type=int, default=0
    )
    worker = sub.add_parser("worker", parents=[remote])
    worker.add_argument("--job")
    worker.add_argument("--count", type=int, default=1)
    sub.add_parser("command", parents=[remote]).add_argument("json_file", type=Path)
    join = sub.add_parser("join", parents=[remote])
    join.add_argument("batch")
    join.add_argument("movie", type=Path)
    args = parser.parse_args()
    if args.mode == "thumb":
        print(thumb(ssl.PEM_cert_to_DER_cert(args.certificate.read_text())))
        return
    if args.mode == "serve":
        serve(args)
        return
    client = Client(
        args.url,
        (args.tenant, args.pid, args.rev),
        args.ca,
        args.cert,
        args.key,
        args.token,
    )
    if args.mode == "worker":
        need(
            1 <= args.count <= 100 and (not args.job or args.count == 1), "任务数量无效"
        )
        for _ in range(args.count):
            answer = runner.worker(client, args.job)
            print(compact(answer), flush=True)
            if answer.get("status") == "empty":
                break
    elif args.mode == "state":
        print(compact(client.call(f"/state?cursor={args.cursor}")))
    elif args.mode == "join":
        print(compact(split.join(client, args.batch, args.movie)))
    else:
        body = json.loads(args.json_file.read_bytes())
        need(
            body.get("action")
            not in ("claim", "renew", "fail", "invite", "revoke", "grant"),
            "请使用专用节点或组织策略",
        )
        print(compact(client.call("/command", body)))


if __name__ == "__main__":
    try:
        main()
    except ResponseError as error:
        raise SystemExit(str(error)) from None
    except Exception:  # noqa: BLE001 - suppress paths, secrets and claim values at the CLI boundary
        raise SystemExit(
            "企业节点操作失败。请核对 TLS、策略、身份和命令，不要重复提交未确认的工单。"
        ) from None
