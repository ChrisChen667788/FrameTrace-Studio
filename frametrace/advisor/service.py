"""Local workbench APIs. A route by itself has no side effects."""

from ..egress8 import check_run
from ..workbench import checked, execute
from . import policy, runner
from .catalog import manifest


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

    @app.post(root + "/events")
    def events(pid: str, v: int, body: dict):
        from ..decision_local.events import corrections

        return corrections(get_store(), pid, v, body)

    @app.post(root + "/evidence")
    def evidence(pid: str, v: int, body: dict):
        from .evidence import record

        return record(get_store(), pid, v, body)

    @app.post(root + "/plan")
    def match(pid: str, v: int, body: dict):
        return runner.checked_plan(get_store(), pid, v, body)

    @app.post(root + "/circuit")
    def review_circuit(pid: str, v: int, body: dict):
        from . import circuit_review

        store = get_store()
        row = execute(store, pid, v, "circuit", body, {}, {"circuit": circuit_review})
        check_run(store, row)
        checked(store, row, "circuit.json")
        return row

    @app.post(root + "/slurry")
    def review_slurry(pid: str, v: int, body: dict):
        from . import slurry

        store = get_store()
        row = execute(store, pid, v, "slurry", body, {}, {"slurry": slurry})
        check_run(store, row)
        checked(store, row, "review.json")
        return row

    @app.post(root + "/execute")
    def run(pid: str, v: int, body: dict):
        store = get_store()
        row = execute(store, pid, v, "x602", body, {}, {"x602": runner})
        check_run(store, row)
        checked(store, row, "advisor.json")
        return row
