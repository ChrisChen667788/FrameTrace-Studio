"""Local operator signed snapshots. A pinned verification key lives outside the cache."""

from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess, json, os, zipfile
from . import collab as c


def run(*args):
    p = subprocess.run(
        ["openssl", *map(str, args)],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=12,
    )
    c.need(p.returncode == 0, "只读包签名或校验失败。请检查独立信任的公钥与 OpenSSL 3")
    return p.stdout


def snapshot(store, key, card, j, path, signer):
    data, meta = c.media(store, key, card, j, offline=True)
    meta["schema"] = "FrameTrace/read-only/1"
    meta["recipient"] = c.team.key(card)
    manifest = c.compact(meta).encode()
    with TemporaryDirectory() as t:
        f = Path(t) / "manifest"
        f.write_bytes(manifest)
        sig = run("pkeyutl", "-sign", "-rawin", "-inkey", signer, "-in", f)
    # Reauthorize after the private signing operation. No raw credentials are archived.
    data2, current = c.media(store, key, card, j, offline=True)
    c.need(
        data == data2 and all(meta[k] == v for k, v in current.items()),
        "签发期间权限变化",
    )
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o400), "wb"
    ) as out:
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("manifest.json", manifest)
            z.writestr("signature", sig)
            z.writestr("object", data)
    return meta


def read(key, card, j, path, pinned_public):
    with zipfile.ZipFile(path) as z:
        c.need(
            z.namelist() == ["manifest.json", "signature", "object"]
            and all(
                i.compress_type == 0 and i.file_size <= cap
                for i, cap in zip(z.infolist(), (8192, 4096, 24 * 1024**2))
            ),
            "不是受支持的只读包",
        )
        manifest = z.read("manifest.json")
        with TemporaryDirectory() as t:
            m, s = Path(t) / "manifest", Path(t) / "sig"
            m.write_bytes(manifest)
            s.write_bytes(z.read("signature"))
            run(
                "pkeyutl",
                "-verify",
                "-pubin",
                "-rawin",
                "-inkey",
                pinned_public,
                "-in",
                m,
                "-sigfile",
                s,
            )
        meta = json.loads(manifest)
        c.need(
            meta["schema"] == "FrameTrace/read-only/1"
            and meta["mode"] == "readonly"
            and not meta["manufacturing"]
            and (meta["tenant"], meta["pid"], meta["rev"]) == key
            and meta["job"] == j
            and meta["expires"] > c.now()
            and meta["recipient"] == c.team.key(card),
            "只读授权已过期或范围不符",
        )
        data = z.read("object")
        c.need(c.sha(data) == meta["sha"], "只读文件损坏")
        return data, meta
