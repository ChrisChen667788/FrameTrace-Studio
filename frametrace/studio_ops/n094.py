"""No code or expressions are accepted. Only anonymous counters enter the worker."""

import subprocess, sys, json, tempfile
from ..production import spec, grid, option, need, dump, result, fingerprint
from .v500 import code, transaction, positive

SPEC = spec(
    "最小权限统计扩展",
    "只允许匿名工程计数，清单不能含代码、网络或路径。隔离进程限时两秒。新版本需先禁用旧版。",
    option("action", "操作", "启用", "运行", "禁用"),
    grid(
        "manifest",
        "扩展清单",
        dict(name="stats", api=1, version=1, metrics=["shots", "params"]),
    ),
)
WORKER = """import json,sys
d=json.load(sys.stdin)
print(json.dumps({k:d["values"][k] for k in d["fields"]}))
"""


def run(ctx, d):
    m = d["manifest"]
    need(
        type(m) == dict
        and set(m) == {"name", "api", "version", "metrics"}
        and type(m["api"]) == int
        and m["api"] == 1,
        "清单不兼容",
    )
    k = code(m["name"])
    ver = positive(m["version"])
    fields = m["metrics"]
    action = d["action"]
    sha = fingerprint(m)
    need(
        type(fields) == list
        and 0 < len(fields) <= 2
        and all(x in ("shots", "params") for x in fields)
        and len(set(fields)) == len(fields),
        "扩展权限超界",
    )
    with transaction(ctx) as db:
        db.execute(
            "create table if not exists ft8_plugins(pid text,name text,version int,digest text,active int,primary key(pid,name))"
        )
        r = db.execute(
            "select * from ft8_plugins where pid=? and name=?", (ctx.pid, k)
        ).fetchone()
        if action == "启用":
            need(
                not r or r["digest"] == sha or not r["active"] and r["version"] < ver,
                "请禁用旧版并递增版本",
            )
            db.execute(
                "insert or replace into ft8_plugins values(?,?,?,?,1)",
                (ctx.pid, k, ver, sha),
            )
        else:
            need(r and r["digest"] == sha and r["active"], "清单不符或扩展已禁用")
            if action == "禁用":
                db.execute(
                    "update ft8_plugins set active=0 where pid=? and name=?",
                    (ctx.pid, k),
                )
            else:
                need(action == "运行", "操作无效")
                vals = {
                    "shots": len(ctx.project.shots),
                    "params": len(ctx.project.params or {}),
                }
                payload = dict(values={f: vals[f] for f in fields}, fields=fields)
                with tempfile.TemporaryDirectory() as td:
                    try:
                        proc = subprocess.run(
                            [sys.executable, "-I", "-S", "-c", WORKER],
                            cwd=td,
                            env={},
                            input=json.dumps(payload),
                            capture_output=True,
                            text=True,
                            check=True,
                            timeout=2,
                        )
                    except (OSError, subprocess.SubprocessError) as e:
                        raise ValueError("扩展中断") from e
                metrics = json.loads(proc.stdout)
                need(metrics == payload["values"], "输出不符合权限")
                dump(ctx, "statistics.json", metrics)
                return result("已完成匿名统计", [metrics], digest=sha)
    return result(f"扩展 {k} · 已{action}", digest=sha)
