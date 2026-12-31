"""Read the same embedded attachments in the workbench and in private backups."""

import base64
import re
import sqlite3

from ..store import Stale
from .core import DATA_LIMIT, checked_files, encode, parse, sha

MAX_DEPTH = 128


def embedded_keys(inputs):
    """Track the source bytes as well as the parameter hash on every new run."""
    keys = set()
    stack = [inputs]
    while stack:
        value = stack.pop()
        if isinstance(value, list):
            stack.extend(value)
        elif isinstance(value, dict):
            for name, v in value.items():
                if isinstance(v, str) and re.fullmatch(
                    r"(?:wav|png)(?:_[ab])?|base64", name
                ):
                    try:
                        keys.add(sha(base64.b64decode(v, validate=True)))
                    except ValueError as err:
                        raise ValueError("原件编码有误") from err
                elif isinstance(v, str) and v.startswith("data:image/"):
                    from ..art_review.scene import unbox

                    keys.add(sha(unbox(v)[1]))
                else:
                    stack.append(v)
    return keys


def media_keys(step, inputs):
    # The original catalogue also accepts free-form text and JSON unrelated
    # to media. Only inspect its actual audio and image tasks.
    if 191 <= step <= 197 or step in (199, 200, 221, 224) or 251 <= step <= 550:
        return embedded_keys(inputs)
    return set()


def record_sources(db, pid, job_id, media, inputs, report):
    # All three catalogues expand ancestry using the canonical input hash.
    # Replacing a parameter cannot hide withdrawal of a source file.
    db.executemany(
        "insert or ignore into art_sources values(?,?,?,?)",
        [(pid, inputs, key, job_id) for key in media]
        + [
            (pid, f["sha256"], inputs, job_id)
            for f in report["files"]
            if f["sha256"] != inputs
        ],
    )


def backfill_media(db, pid):
    """Bridge earlier PCM, image and small handoff runs without rewriting them."""
    # Earlier 547 jobs had output links, but no edge from inputs to received bytes.
    # Reading the same project repeatedly only checks the index for linked jobs.
    rows = db.execute(
        """select * from lab_runs r where pid=? and
        (step between 191 and 197 or step in (199,200,221,224,547))
        and not exists (select 1 from art_sources a
            where a.pid=r.pid and a.batch=r.job and (r.step!=547 or a.asset=r.input_hash))""",
        (pid,),
    )
    for row in rows:
        inputs, report = checked_row(db, row)
        record_sources(
            db,
            pid,
            row["job"],
            media_keys(row["step"], inputs),
            row["input_hash"],
            report,
        )


def checked_row(db, row):
    try:
        if (
            sha(row["input"]) != row["input_hash"]
            or sha(row["report"]) != row["report_hash"]
        ):
            raise ValueError()
        inputs = parse(row["input"])
        report = parse(row["report"], DATA_LIMIT + 256)
        unsigned = {k: v for k, v in report.items() if k != "result_sha256"}
        if (
            report["catalog"] != row["profile"]
            or report["input_sha256"] != row["input_hash"]
            or report["step"] != row["step"]
            or report["scope"] != "local"
            or report["result_sha256"] != sha(encode(unsigned))
            or report["published"] is not False
            or report["independent_acceptance"] is not False
            or report["summary"][:250] != row["summary"]
        ):
            raise ValueError()
        files = {
            f[0]: f[1]
            for f in db.execute(
                "select name,body from lab_files where job=?", (row["job"],)
            )
        }
        expected = sorted(report["files"], key=lambda f: f["name"])
        observed = sorted(checked_files(files), key=lambda f: f["name"])
        if expected != observed or row["bytes"] != (
            len(row["input"]) + len(row["report"]) + sum(map(len, files.values()))
        ):
            raise ValueError()
        return inputs, report
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise Stale("制作记录、输入或附件缺失或被替换，已停止回读") from exc


def check_snapshot(db):
    tables = {
        r[0]
        for r in db.execute(
            "select name from sqlite_master where type='table' and name in ('lab_runs','lab_files')"
        )
    }
    if not tables:
        return
    if len(tables) != 2 or any(
        db.execute("pragma foreign_key_check(" + name + ")").fetchone() is not None
        for name in tables
    ):
        raise ValueError("制作记录缺少关联工程或附件表")
    if db.execute(
        """select 1 from lab_runs c left join lab_runs p on p.job=c.parent
        where c.parent is not null and (p.id is null or p.id>=c.id
          or p.pid<>c.pid or p.v<>c.v or p.step<>c.step) limit 1"""
    ).fetchone():
        raise ValueError("制作记录来源链不符")
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    for row in cursor.execute("select * from lab_runs"):
        checked_row(db, row)
