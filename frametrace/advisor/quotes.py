"""Read-only comparison with an independently pinned local quote archive.

The book is a supervisor's assertion. Neither a matching digest nor a model
identifier authenticates a vendor. No payment, dispatch or approval happens here.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
from time import time
from types import SimpleNamespace

from ..art_review import bridge
from ..art_review.scene import PROVIDERS
from ..desk import current
from ..pipeline_registry.guard import read_json
from ..power_review.common import fields
from ..production import fingerprint, need
from .catalog import validate_object
from .datafilm import code, integer, rows
from .router import scene_key, task_hash

BOOK = "ft-quote-book/1"
LINE = "ft-quote-line/1"
LIMIT = 32 * 1024**2
MICROS_PER_FEN = 10_000


def _micros(value):
    """Read up to six decimal yuan places. No float or per-image rounding."""
    need(
        type(value) is str
        and re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:\.[0-9]{1,6})?", value),
        "精细报价须为最多六位小数的人民币元字符串",
    )
    major, _, minor = value.partition(".")
    return int(major) * 1_000_000 + int(minor.ljust(6, "0"))


def _yuan(micros):
    whole, part = divmod(micros, 1_000_000)
    return f"{whole}.{part:06d}".rstrip("0").rstrip(".")


def _digest(value):
    need(type(value) is str and re.fullmatch("[0-9a-f]{64}", value), "报价来源摘要无效")
    return value


def _read(path, pin, limit):
    # Paths are supervisor-controlled. A client can supply only the expected pin.
    need(
        path.is_file() and not path.is_symlink() and 0 < path.stat().st_size <= limit,
        "来源文件缺失、为空、为链接或超出容量",
    )
    with path.open("rb") as f:
        raw = f.read(limit + 1)
    need(
        0 < len(raw) <= limit and sha256(raw).hexdigest() == pin,
        "报价凭据内容与登记摘要不符",
    )
    return raw


def _load(db, root, pin):
    database = next(
        row[2] for row in db.execute("pragma database_list") if row[1] == "main"
    )
    need(database, "报价须使用本机工作区")
    workspace = Path(database).resolve().parent
    need(root is None or Path(root).resolve() == workspace, "报价工作区与数据库不符")
    raw = os.getenv("FT_QUOTE_BOOK", "")
    need(
        raw and os.getenv("FT_QUOTE_SHA256") == _digest(pin),
        "请核对管理员配置的报价来源与独立摘要",
    )
    path = Path(raw)
    need(
        path.is_absolute() and not path.is_symlink(), "报价簿须为本机绝对路径的普通文件"
    )
    folder = path.parent.resolve(strict=True)
    need(not folder.is_relative_to(workspace), "请将报价来源独立保存在工作区外")
    book = validate_object(read_json(_read(folder / path.name, pin, 900000)))
    fields(
        book, "schema mode project revision task scene reviewer checked sheet sources"
    )
    need(
        book["schema"] == BOOK and book["mode"] in ("reviewed", "fixture"),
        "报价来源类型无效",
    )
    return workspace, folder, book


def _scope(db, pid, v, task, scene):
    need(
        type(pid) is str and re.fullmatch("[0-9a-f]{32}", pid) and scene is not None,
        "报价来源须指定工程、用户、阶段与材料类别",
    )
    current(db, pid, integer(v, 1))
    need(
        not db.execute(
            "select 1 from desk_archive where pid=? and archived=1", (pid,)
        ).fetchone(),
        "归档工程只读",
    )
    return {
        "project": pid,
        "revision": v,
        "task": _digest(task),
        "scene": _digest(scene),
    }


def _ledger(db, pid, sheet, has_art):
    from ..enterprise8.meter import usage

    tables = {
        r[0] for r in db.execute("select name from sqlite_master where type='table'")
    }
    limits = (
        db.execute("select cap, slots from ft8_limit where pid=?", (pid,)).fetchone()
        if "ft8_limit" in tables
        else None
    )
    has_costs = "ft8_cost" in tables
    if not limits:
        need(
            not has_costs
            or not db.execute("select 1 from ft8_cost where pid=?", (pid,)).fetchone(),
            "已有费用记录，缺少项目额度",
        )
        return "not_configured"
    need(has_costs, "项目账本不完整")
    used, active = usage(db, pid)
    need(
        not db.execute(
            "select 1 from ft8_cost where pid=? and state='争议冻结'", (pid,)
        ).fetchone(),
        "项目有争议费用，请先复核",
    )
    need(
        sheet["cap"] <= limits[0] and sheet["spent"] == used,
        "报价单上限或已用金额与项目账本不符",
    )
    need(
        not has_art or active + len(PROVIDERS) <= limits[1], "三家同题可用并行名额不足"
    )
    return "matched"


def _expected(db, workspace, pid, v, sheet):
    """Derive the entire supplier set and the current loopback plan locally."""
    result = {}
    config = None
    for item in sheet["items"]:
        action = item["id"]
        if "art" not in item:
            result[action, None] = {"unit": item["unit"], "quantity": item["quantity"]}
            continue
        plan = item["art"]
        if config is None:
            config = bridge.settings()
        need(set(config) == set(PROVIDERS), "请先核对本机三家连接器设置")
        need(
            len({cfg["maxCents"] for cfg in config.values()}) == 1,
            "三家同题的单家预算上限必须相同",
        )
        ref = plan.get("referenceSha256")
        if ref is not None:
            _digest(ref)
            need(
                db.execute(
                    "select 1 from sqlite_master where name='rights_log'"
                ).fetchone(),
                "参考图缺少本机许可记录",
            )
            from ..egress8 import art_ancestry

            for asset in art_ancestry(db, pid, {ref}):
                permission = db.execute(
                    "select pid,scope,until from rights_log where sha=? order by id desc limit 1",
                    (asset,),
                ).fetchone()
                need(
                    permission
                    and permission[0] == pid
                    and permission[1] in ("仅内部", "允许展示")
                    and permission[2] >= date.today().isoformat(),
                    "参考图许可已撤回、过期或不在本项目",
                )
        scene = SimpleNamespace(
            contract=plan["contract"], brief={"referenceSha256": ref}
        )
        fresh = bridge.estimate(workspace / pid / "art-review" / str(v), scene, config)
        need(
            fingerprint(fresh) == fingerprint(plan),
            "三家同题计划与本机设置、版本或上限不符",
        )
        for r in fresh["providers"]:
            result[action, r["id"]] = {
                "unit": r["maxCents"],
                "quantity": item["quantity"],
                "model": r["model"],
                "revision": r["revision"],
                "contract": fresh["contract"],
                "referenceSha256": ref,
            }
    return result


def _origins(folder, book, expected, checked):
    pins = rows(book["sources"], len(expected), len(expected))
    remaining = LIMIT
    vendors = {}
    originals = set()
    origins = []
    for pin in pins:
        line = validate_object(
            read_json(_read(folder / (_digest(pin) + ".json"), pin, 16384))
        )
        fields(
            line,
            "schema mode ref provider id issued expires currency quantity",
            "model revision contract referenceSha256 original unit total unit_yuan total_yuan",
        )
        ref = code(line["ref"])
        provider = code(line["provider"])
        need(
            line["schema"] == LINE
            and line["mode"] == book["mode"]
            and line["currency"] == "CNY",
            "来源格式、类型或币种不符",
        )
        issued = integer(line["issued"], 1, checked)
        integer(line["expires"], book["sheet"]["expires"], 2**63 - 1)
        action = code(line["id"])
        # Do not allow a single-vendor line to stand in for a three-way plan.
        key = (action, None) if (action, None) in expected else (action, provider)
        need(key in expected, "报价供应商、动作重复或不匹配")
        match = expected.pop(key)
        # The same ceiling applies to all three vendors. A lower quoted
        # unit does not release the unused reservation or affect grading.
        precise = "unit_yuan" in line
        keys = {"unit_yuan", "total_yuan"} if precise else {"unit", "total"}
        need(
            keys == line.keys() & {"unit", "total", "unit_yuan", "total_yuan"}
            and (not precise or key[1] is not None),
            "报价单位不能混用，精细计价仅支持三家同题",
        )
        unit = (
            _micros(line["unit_yuan"])
            if precise
            else integer(line["unit"]) * MICROS_PER_FEN
        )
        total = (
            _micros(line["total_yuan"])
            if precise
            else integer(line["total"]) * MICROS_PER_FEN
        )
        ceiling = match.pop("unit")
        need(
            unit == ceiling * MICROS_PER_FEN
            if key[1] is None
            else unit <= ceiling * MICROS_PER_FEN,
            "单价与登记不符或超过同题预算上限",
        )
        need(
            (key[1] is not None or provider.casefold() not in PROVIDERS)
            and {k: line[k] for k in match if k in line} == match
            and (
                key[1] is not None
                or not {"model", "revision", "contract", "referenceSha256"}
                & line.keys()
            ),
            "报价行与同题任务、数量、单价或模型版本不符",
        )
        need(
            integer(line["quantity"], 1) * unit == total,
            "报价小计与数量、单价不符",
        )
        origin = {
            "id": action,
            "provider": provider,
            "ref": ref,
            "issued": issued,
            "expires": line["expires"],
            "quantity": line["quantity"],
            **{k: line[k] for k in keys},
            "ceiling": ceiling,
            "digest": pin,
        }
        if book["mode"] == "reviewed":
            original = _digest(line.get("original"))
            need(
                vendors.setdefault(original, provider) == provider,
                "三家须提供各自来源原件",
            )
            if original not in originals:
                raw = _read(
                    folder / (original + ".source"),
                    original,
                    min(remaining, 8 * 1024**2),
                )
                remaining -= len(raw)
                originals.add(original)
            origin["original"] = original
        else:
            need("original" not in line, "演练单请移除原件声明")
        origins.append(origin)
    return origins


def _check(db, root, pid, v, task, scene, pin, now, supplied=None):
    from .evidence import pricing

    try:
        scope = _scope(db, pid, v, task, scene)
        workspace, folder, book = _load(db, root, pin)
        need(
            type(book["revision"]) is int
            and all(book[k] == val for k, val in scope.items()),
            "报价来源不属于当前工程、修订、任务或场景",
        )
        checked = integer(book["checked"], 1, now)
        sheet = fields(book["sheet"], "ref currency cap spent expires items")
        sheet = {**sheet, "source": pin}
        need(
            supplied is None or fingerprint(sheet) == fingerprint(supplied),
            "报价单与已固定的报价来源不符",
        )
        normalized = pricing(sheet, now)
        expected = _expected(db, workspace, pid, v, sheet)
        ledger = _ledger(db, pid, sheet, any(k[1] is not None for k in expected))
        origins = _origins(folder, book, expected, checked)
        precise_ids = {r["id"] for r in origins if "unit_yuan" in r}
        amounts = {
            k: _yuan(
                sum(
                    _micros(r["total_yuan"])
                    if "total_yuan" in r
                    else r["total"] * MICROS_PER_FEN
                    for r in origins
                    if r["id"] == k
                )
            )
            for k in precise_ids
        }
        source = {
            "digest": pin,
            "kind": "local_record",
            "mode": book["mode"],
            "issued": max(r["issued"] for r in origins),
            "expires": sheet["expires"],
            "reviewer": code(book["reviewer"]),
            "checked": checked,
            "ledger": ledger,
            "origins": origins,
            "quoted": {
                k: sum(r["total"] for r in origins if r["id"] == k)
                for k in normalized["costs"]
                if k not in precise_ids
            },
            **({"quoted_yuan": amounts} if amounts else {}),
            "independent_acceptance": False,
            "dispatched": False,
        }
        return sheet, {**normalized, "source": source}
    except (
        OSError,
        KeyError,
        TypeError,
        RecursionError,
        sqlite3.Error,
        UnicodeError,
    ) as e:
        raise ValueError("请核对本机工作区、报价来源文件与字段") from e


def _current(db, root, pid, v, task_key, scene_key, now):
    pin = os.getenv("FT_QUOTE_SHA256")
    need(pin, "尚未配置独立报价摘要，请核对本机报价来源")
    return _check(db, root, pid, v, task_key, scene_key, _digest(pin), now)


def current_sheet(db, root, pid, v, task_key, scene_key, now):
    """Get the verified sheet without leaking quote files, secrets or local paths."""
    return _current(db, root, pid, v, task_key, scene_key, now)[0]


def verify(db, root, pid, v, task_key, scene_key, sheet, now):
    """Match the exact preflight payload, excluding no browser-controlled fields."""
    need(type(sheet) is dict, "请提交报价单")
    return _check(
        db, root, pid, v, task_key, scene_key, _digest(sheet.get("source")), now, sheet
    )[1]["source"]


def recheck(db, root, pid, event, now):
    """Refresh provenance, rights, ledger and adapter state without trusting the saved totals."""
    sheet = event.get("sheet")
    need(
        type(sheet) is dict and type(sheet.get("source")) is dict,
        "缺少已登记的报价依据",
    )
    pin = _digest(sheet["source"].get("digest"))
    _, normalized = _check(
        db, root, pid, event["revision"], event["key"], event["scene"], pin, now
    )
    need(
        fingerprint(normalized) == fingerprint(sheet),
        "已登记的报价依据发生变化，请重新核对",
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision", required=True, type=int)
    parser.add_argument("--input", required=True, help="Existing task and scene JSON")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--scope",
        action="store_true",
        help="Print the project and scope digests for supervisor preparation",
    )
    mode.add_argument(
        "--sheet-only", action="store_true", help="Only the workbench sheet"
    )
    args = parser.parse_args(argv)
    try:
        with open(args.input, "rb") as f:
            body = validate_object(read_json(f.read(900001), limit=900000))
        root = Path(args.workspace).resolve(strict=True)
        path = root / "workspace.sqlite"
        need(path.is_file() and not path.is_symlink(), "请选择已有工作区")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("begin")
            scope = _scope(
                db,
                args.project,
                args.revision,
                task_hash(body.get("task")),
                scene_key(body.get("scene")),
            )
            result = scope
            if not args.scope:
                sheet, verified = _current(
                    db,
                    root,
                    args.project,
                    args.revision,
                    scope["task"],
                    scope["scene"],
                    int(time()),
                )
                result = (
                    sheet
                    if args.sheet_only
                    else {"sheet": sheet, "source": verified["source"]}
                )
    except (
        OSError,
        sqlite3.Error,
        UnicodeError,
        KeyError,
        TypeError,
        RecursionError,
        ValueError,
    ) as exc:
        reason = (
            str(exc)
            if isinstance(exc, ValueError) and not isinstance(exc, UnicodeError)
            else "无法读取本机工作区或报价来源"
        )
        print(json.dumps({"error": reason}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
