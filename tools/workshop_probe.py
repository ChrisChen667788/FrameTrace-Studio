"""Exercise the real studio ASGI endpoints in a newly seeded local workspace.

Run from the checkout using python -m tools.workshop_probe --out NEW_DIRECTORY.
An HTML or JSON receipt is never treated as a release or customer approval.
"""

import argparse
import hashlib
import io
import json
import shutil
import time
from pathlib import Path
from urllib.parse import quote
from zipfile import ZipFile

from fastapi.testclient import TestClient
from PIL import Image

from frametrace.app import create_app

from .workshop_cases import prepare

MARKER = "FrameTrace isolated workshop fixture v1"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def check(ok, message):
    if not ok:
        raise ValueError(message)


def save(path, obj):
    data = json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False)
    new = path.with_suffix(".tmp")
    new.write_text(data, encoding="utf-8")
    new.replace(path)


def checked_file(record, raw):
    """Inspect the actual downloaded bytes independently of the manifest."""
    check(
        record["size"] == len(raw) and record["sha256"] == digest(raw),
        "文件长度或摘要不一致",
    )
    ext = Path(record["name"]).suffix.lower()
    if ext == ".json":
        json.loads(raw)
    elif ext == ".zip":
        with ZipFile(io.BytesIO(raw)) as z:
            check(z.namelist() and z.testzip() is None, "ZIP CRC 不符")
    elif ext in {".jpg", ".png", ".webp", ".jpeg"}:
        with Image.open(io.BytesIO(raw)) as image:
            image.load()
    elif ext in {".step", ".stp"}:
        check(
            b"ISO-10303-21" in raw[:120] and b"END-ISO-10303-21" in raw[-256:],
            "STEP 头尾不完整",
        )
    elif ext == ".glb":
        check(
            raw[:4] == b"glTF" and int.from_bytes(raw[8:12], "little") == len(raw),
            "GLB 长度不正确",
        )
    elif ext == ".mp4":
        check(
            raw[4:8] == b"ftyp" and b"mdat" in raw and b"moov" in raw, "MP4 容器不完整"
        )
    elif ext == ".wav":
        check(
            raw[:4] in (b"RIFF", b"RF64") and raw[8:12] == b"WAVE" and b"data" in raw,
            "WAV 头部无效",
        )
    else:
        return "sha256"
    return "sha256+" + ext[1:]


class Studio:
    def __init__(self, api, root):
        self.api, self.root = api, root
        self.api.headers.update({"x-frametrace": "local"})
        projects = api.get("/api/projects").raise_for_status().json()
        self.pid = {}
        for row in projects:
            self.pid.setdefault(row["kind"], row["pid"])
        for row in projects:
            pid = row["pid"]
            for _ in range(420):
                state = api.get("/api/p/" + pid).raise_for_status().json()["status"]
                if state not in {"queued", "running"}:
                    break
                time.sleep(1)
            if pid in self.pid.values():
                check(state == "ready", "测试件未就绪")
        self.catalog = {
            r["id"]: r
            for r in api.get("/api/studio/catalog").raise_for_status().json()["tools"]
        }
        self.items = {}

    def project(self, key):
        if key in {"n012", "x503"}:
            return self.relink_pid
        return self.pid["film" if self.catalog[key]["kind"] == "film" else "cad"]

    def base(self, key):
        return (
            "/api/studio/"
            + self.project(key)
            + ("/2" if key in {"n012", "x503"} else "/1")
        )

    def previous(self, key):
        if key not in self.items:
            base = self.base(key)
            rows = (
                self.api.get(base + "/history", params={"op": key})
                .raise_for_status()
                .json()
            )
            check(rows, "缺少前置记录 " + key)
            self.items[key] = (
                self.api.get(base + "/runs/" + rows[0]["rid"]).raise_for_status().json()
            )
        return self.items[key]

    def data(self, key):
        return self.previous(key)["result"].get("data", {})

    def artifact(self, key, name):
        return (
            self.root / self.project(key) / "studio" / self.previous(key)["rid"] / name
        )

    def source(self, kind, name):
        return (self.root / self.pid[kind] / "1" / name).read_bytes()

    def run(self, key, result, inputs=None):
        values, files = prepare(self, key) if inputs is None else inputs
        base = self.base(key)
        result["inputs"] = {
            name: {"bytes": len(raw), "sha256": digest(raw)}
            for name, (_, raw) in files.items()
            if name != "passcard"
        }
        kw = (
            {"files": files, "data": {"input": json.dumps(values, ensure_ascii=False)}}
            if files
            else {"json": values}
        )
        start = time.monotonic()
        reply = self.api.post(base + "/run/" + key, **kw)
        result.update(
            ms=round((time.monotonic() - start) * 1000), http=reply.status_code
        )
        if reply.status_code != 200:
            result.update(
                state="rejected",
                reason=str(reply.json().get("detail", "未返回说明"))[:160],
            )
            return
        row = reply.json()
        check(
            row["op"] == key
            and row["pid"] == self.project(key)
            and row["v"] == (2 if key in {"n012", "x503"} else 1),
            "修订或操作不匹配",
        )
        rid = row["rid"]
        body = row["result"]
        summary = body["summary"]
        check(isinstance(summary, str) and summary.strip(), "缺少运行结论")
        result.update(
            state="verification_failed",
            summary=summary[:160],
            warnings=len(body.get("warnings", [])),
            files=[],
        )
        read = self.api.get(base + "/runs/" + rid)
        check(read.status_code == 200 and read.json() == row, "运行详情回读不一致")
        history = (
            self.api.get(base + "/history", params={"op": key})
            .raise_for_status()
            .json()
        )
        check(
            history[0]["rid"] == rid and history[0]["count"] == len(row["files"]),
            "历史记录不匹配",
        )
        for f in row["files"]:
            reply = self.api.get(
                base + "/runs/" + rid + "/" + quote(f["name"], safe="")
            )
            check(reply.status_code == 200, "成果读取返回 " + str(reply.status_code))
            result["files"].append(f | {"check": checked_file(f, reply.content)})
        self.items[key] = row
        result.update(state="verified", result_sha256=digest(read.content))


def run(out, prefixes=(), resume=False, industry=None):
    marker = out / ".workshop"
    if resume:
        check(
            marker.read_text() == MARKER and not (out / "local").is_symlink(),
            "仅可继续隔离演练",
        )
    else:
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
        marker.write_text(MARKER)
    root = out / "local"
    ledger = out / "workshop.json"
    old = json.loads(ledger.read_text()) if resume and ledger.exists() else {}
    records = {r["id"]: r for r in old.get("tools", [])}
    with TestClient(create_app(root)) as api:
        runner = Studio(api, root)
        runner.industry = industry
        if not resume:
            from frametrace.vault import backup

            backup(root, out / "seed.zip")
        check(
            not prefixes
            or all(any(k.startswith(p) for k in runner.catalog) for p in prefixes),
            "工具筛选无匹配",
        )
        for k, m in runner.catalog.items():
            records.setdefault(k, {"id": k, "title": m["title"], "state": "untested"})
        for k, m in runner.catalog.items():
            if prefixes and not k.startswith(prefixes):
                continue
            check(shutil.disk_usage(out).free > 256 * 1024**2, "剩余空间不足")
            result = {
                "id": k,
                "title": m["title"],
                "kind": m["kind"],
                "material": "synthetic",
                "state": "fixture_failed",
            }
            if industry and k in {"n017", "n018"}:
                result["material"] = "local_industry_reports"
            if industry and k == "n019":
                result["material"] = "local_review_cut"
            try:
                runner.run(k, result)
            except Exception as exc:  # noqa: BLE001 - isolate a failed probe, continue the remaining catalog
                result["reason"] = (
                    type(exc).__name__
                    + ": "
                    + str(exc).replace(str(root), "<fixture>")[:160]
                )
            records[k] = result
            print(k, result["state"], result.get("reason", ""), flush=True)
            states = [records[j]["state"] for j in runner.catalog]
            save(
                ledger,
                {
                    "version": api.get("/api/studio/catalog").json()["version"],
                    "total": len(states),
                    "counts": {s: states.count(s) for s in sorted(set(states))},
                    "scope": "隔离 ASGI，真实工具执行与回读。示例材料、本地角色及模拟订单，不代表客户、供应商或发行通过。",
                    "tools": [records[j] for j in runner.catalog],
                },
            )
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--industry",
        type=Path,
        help="可选，历史核验 JSON 与候选片目录，仅用于 n017、n018、n019。",
    )
    parser.add_argument("--only", nargs="+", default=[])
    args = parser.parse_args()
    records = run(args.out, tuple(args.only), args.resume, args.industry)
    if any(
        r["state"] != "verified"
        for k, r in records.items()
        if not args.only or k.startswith(tuple(args.only))
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
