"""Offline API tests with the real app, SQLite store, plans, ledger and files."""

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.projects import sample


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    root = tmp_path_factory.mktemp("advisor-workspace")
    # One dormant revision avoids triggering the first-launch demo renderer.
    with closing(sqlite3.connect(root / "workspace.sqlite")) as db, db:
        db.execute(
            "create table revision(pid text,v integer,body text,reason text,saved text default current_timestamp,primary key(pid,v))"
        )
        db.execute(
            "insert into revision(pid,v,body,reason) values(?,1,?,'fixture')",
            ("0" * 32, sample("flange").model_dump_json()),
        )
    with TestClient(create_app(root), headers={"x-frametrace": "local"}) as http:
        http.workspace = root
        yield http


def new_project(http, kind="flange"):
    p = (
        http.post("/api/new", data={"kind": kind, "title": "合成案例"})
        .raise_for_status()
        .json()
    )
    assert p["v"] == 1
    return p["pid"]


@pytest.fixture
def pid(client):
    return new_project(client)
