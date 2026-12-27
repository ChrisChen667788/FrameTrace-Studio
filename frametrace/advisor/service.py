"""Local workbench APIs. A route by itself has no side effects."""

from ..egress8 import check_run
from ..workbench import checked, execute
from . import policy, runner
from .catalog import manifest
from .router import plan


def mount(app, get_store):
    @app.get("/api/advisor/catalog")
    def catalog():
        return manifest()

    root = "/api/advisor/{pid}/{v}"

    @app.get(root + "/preferences")
    def prefs(pid: str, v: int):
        with get_store().tx() as db:
            return policy.read(db, pid, v)

    @app.post(root + "/preferences")
    def edit(pid: str, v: int, body: dict):
        with get_store().tx() as db:
            return policy.edit(db, pid, v, body)

    @app.post(root + "/plan")
    def match(pid: str, v: int, body: dict):
        _, project = get_store().read(pid, v)
        return plan(pid, v, project, body, prefs(pid, v))

    @app.post(root + "/execute")
    def run(pid: str, v: int, body: dict):
        store = get_store()
        row = execute(store, pid, v, "x602", body, {}, {"x602": runner})
        check_run(store, row)
        checked(store, row, "advisor.json")
        return row
