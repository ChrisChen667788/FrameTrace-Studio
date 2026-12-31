"""Freeze expected transitions before replaying #82/83 on disposable workspaces.

No provider calls, user data, semantic model or external credentials are needed.
The corpus specifies operational rules. It cannot measure human style preference.
"""

import argparse
import hashlib
import json
import os
import tempfile
import time
from collections import Counter
from pathlib import Path
from unittest.mock import patch

SCOPE = {"user": "reviewer", "stage": "review", "evidence": "table"}
AMBIGUOUS = "请核查分组规则"
POWER, BANK = "power_compare", "bank_rules"
PHOTO, MESH, SECTION = "plant_photos", "plant_winding", "plant_section"
REVOKED = hashlib.sha256(b"synthetic-camera-source").hexdigest()
PHOTO_INPUT = {"wanted": ["cam17"], "photos": [{"id": "cam17", "sha256": REVOKED}]}
GEOMETRY = {
    "points_mm": [[0, 0, 0], [18, 0, 0], [0, 11, 0], [0, 0, 33]],
    "triangles": [[0, 1, 2], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
}


def corpus(groups=100):
    """Requests and assertions are built without importing the router."""
    cases = []

    def case(name, task, scene=SCOPE):
        actions = []
        cases.append({"id": name, "actions": actions})
        common = {"task": task, "scene": scene}

        def add(op, body, *, pid="A", http=200, **expect):
            actions.append(
                {
                    "op": op,
                    "project": pid,
                    "body": body,
                    "expect": {"http": http, **expect},
                }
            )

        def plan(status, *ids, pid="A", request=None, **expect):
            body = {**common, "demo": True, **(request or {})}
            if "inputs" in body:
                del body["demo"]
            add("plan", body, pid=pid, status=status, steps=list(ids), **expect)

        def edit(epoch, key, reason=None, *, pid="A", **extra):
            event = (
                {"op": "undo", "ref": key}
                if type(key) is int
                else {**common, "op": "avoid", "reason": reason, "id": key}
                if reason
                else {**common, "op": "prefer", "id": key}
            )
            add("preferences", {"epoch": epoch, "changes": [event], **extra}, pid=pid)

        def quote(epoch, unit):
            sheet = {
                "ref": "LOCAL-TEST",
                "currency": "CNY",
                "spent": 13,
                "cap": 100,
                "ttl": 3600,
                "items": [
                    {"id": MESH, "unit": unit, "quantity": 3},
                    {"id": SECTION, "unit": 12, "quantity": 1},
                ],
            }
            add(
                "evidence",
                {**common, "epoch": epoch, "op": "quote", "sheet": sheet},
                dispatched=False,
            )

        def check(epoch, key, material, http=200):
            add(
                "evidence",
                {**common, "op": "qc", "id": key, "input": material, "epoch": epoch},
                http=http,
            )

        return add, plan, edit, quote, check

    # A pair shares task, user and local scope but has different project decisions.
    for i in range(groups):
        scene = {
            "user": f"review-{i:03}",
            "stage": f"s{i % 5}",
            "evidence": f"data-{i % 4}",
        }
        _, plan, edit, _, _ = case(f"scope-{i:03}", AMBIGUOUS, scene)
        mine, theirs = (POWER, BANK) if i % 2 == 0 else (BANK, POWER)
        plan("ask", save_options=True)
        edit(0, mine, preview=True)
        plan("ask", original=True)
        edit(0, mine)
        plan(
            "matched", mine, request={"task": " 请 核查\u200b分组 规则 "}, original=True
        )
        plan("ask", pid="B", original=True)
        edit(0, theirs, pid="B")
        plan("matched", theirs, pid="B", original=True)
        for axis in scene:
            plan("ask", request={"scene": {**scene, axis: "another"}}, original=True)
        plan("ask", request={"task": AMBIGUOUS + "明细"})
        edit(1, 1)
        plan("ask", original=True)
        plan("matched", theirs, pid="B", original=True)

    for reason in ("wrong", "style", "budget", "quality"):
        add, plan, edit, quote, check = case("feedback-" + reason, "检查三角网格绕序")
        selected = {"manual": [MESH], "inputs": {MESH: GEOMETRY}}
        plan("matched", MESH)
        edit(0, MESH, reason)
        plan("ask", excluded=[MESH])
        plan("blocked", MESH, request=selected, excluded=[MESH])
        edit(1, MESH)
        plan("blocked", MESH, request=selected)
        plan("matched", MESH, request={"scene": {**SCOPE, "user": "second"}})
        plan("matched", MESH, pid="B")
        quote(2, 29)
        check(3, MESH, GEOMETRY)
        plan(
            "matched" if reason in ("budget", "quality") else "blocked",
            MESH,
            request=selected,
        )
        edit(4, 1)
        plan("matched", MESH, request=selected)

    add, plan, edit, quote, check = case("permission-dominates", "检查三角网格绕序")
    edit(0, MESH, "permission")
    edit(1, MESH, "style")
    edit(2, SECTION)
    plan("blocked", reason="权限")
    plan("blocked", request={"manual": [SECTION]}, reason="权限")
    check(3, MESH, GEOMETRY, 422)
    edit(3, 2)
    plan("blocked", reason="权限")
    edit(4, 1)
    plan("matched", SECTION)

    add, plan, edit, quote, check = case("rights-photo", "现场照片去重")
    order = {"manual": [PHOTO], "inputs": {PHOTO: PHOTO_INPUT}}
    check(0, PHOTO, PHOTO_INPUT)
    plan("matched", PHOTO, request=order)
    add("revoke", {"hash": REVOKED, "action": "撤回", "proof": "回放夹具撤回"})
    for pid in ("A", "B"):
        plan("blocked", request=order, pid=pid, rights=True)
    check(1, PHOTO, PHOTO_INPUT, 422)
    add("execute_prior", {}, http=[409, 422, 403])
    plan(
        "matched",
        PHOTO,
        request={
            "manual": [PHOTO],
            "inputs": {
                PHOTO: {
                    "wanted": ["cam17"],
                    "photos": [{"id": "cam17", "sha256": "b" * 64}],
                }
            },
        },
        pid="B",
    )

    add, plan, edit, quote, check = case("budget-boundary", "检查三角网格绕序设备剖面")
    quote(0, 29)
    plan("matched", MESH, request={"manual": [MESH]}, total=87)
    plan("blocked", MESH, SECTION, request={"manual": [MESH, SECTION]}, total=99)
    quote(1, 30)
    plan("blocked", MESH, request={"manual": [MESH]}, total=90)
    plan("matched", SECTION)
    edit(2, 2)
    plan("matched", MESH, request={"manual": [MESH]}, total=87)
    plan("ask")

    add, plan, edit, quote, check = case("quality-invalidates", "检查三角网格绕序")
    selected = {"manual": [MESH], "inputs": {MESH: GEOMETRY}}
    check(0, MESH, GEOMETRY)
    edit(1, MESH, "quality")
    plan("blocked", MESH, request=selected)
    check(2, MESH, GEOMETRY)
    plan("matched", MESH, request=selected)
    changed = {**GEOMETRY, "points_mm": [[0, 0, 0], [19, 0, 0], [0, 11, 0], [0, 0, 33]]}
    plan("blocked", MESH, request={**selected, "inputs": {MESH: changed}})
    check(3, MESH, {**changed, "triangles": GEOMETRY["triangles"][:2]})
    plan("blocked", MESH, request=selected)
    check(4, MESH, GEOMETRY)
    plan("matched", MESH, request=selected)

    for key in (MESH, BANK):
        add, plan, edit, quote, check = case(
            "ambiguous-" + key, "检查plant_winding与bank_rules"
        )
        edit(0, key, "style")
        # One cross-domain clause is not authority to silently discard a task.
        plan("ask", excluded=[key])
    _, plan, edit, _, _ = case("style-does-not-leak", AMBIGUOUS)
    edit(0, POWER)
    edit(1, POWER, "style")
    plan("ask", excluded=[POWER])
    edit(2, 2)
    plan("matched", POWER)
    return {"schema": 1, "groups": groups, "cases": cases}


def encoded(data):
    return (
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        + "\n"
    ).encode()


def freeze(path, groups=100):
    if not 1 <= groups <= 100:
        raise ValueError("组数必须为 1 至 100")
    data = encoded(corpus(groups))
    with path.open("xb") as fp:
        fp.write(data)
    return hashlib.sha256(data).hexdigest()


def read_corpus(path, sha):
    if path.stat().st_size > 6_000_000:
        raise ValueError("题集过大")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("题集摘要不符")
    count = json.loads(data)["groups"]
    if (
        type(count) is not int
        or not 1 <= count <= 100
        or encoded(corpus(count)) != data
    ):
        raise ValueError("输入和预期必须匹配内置题集")
    return corpus(count)


def check(expect, got, original):
    if expect.get("rights"):
        detail = got.get("reason", "")
        denied = got["http"] in (403, 422) or got.get("status") == "blocked"
        return (
            []
            if denied
            and any(word in detail for word in ("权限", "受限", "授权", "撤回", "许可"))
            else ["rights"]
        )
    errors = []
    for key, value in expect.items():
        if key == "save_options":
            valid = bool(got.get("options"))
        elif key == "original":
            valid = bool(original) and original == got.get("options")
        elif key == "excluded":
            valid = set(value) <= set(got.get(key, [])) and set(value).isdisjoint(
                got.get("options", [])
            )
        elif key == "reason":
            valid = value in got.get(key, "")
        elif key == "http" and isinstance(value, list):
            valid = got["http"] in value
        else:
            valid = key in got and type(got[key]) is type(value) and got[key] == value
        if not valid:
            errors.append(key)
    return errors


def evaluate(http, case):
    projects = {}
    for which in ("A", "B"):
        projects[which] = (
            http.post("/api/new", data={"kind": "flange", "title": "路由复核"})
            .raise_for_status()
            .json()["pid"]
        )
    rows = []
    original = []
    prior = None
    for seq, action in enumerate(case["actions"], 1):
        pid = projects[action["project"]]
        op = action["op"]
        body = action["body"]
        route = f"/api/advisor/{pid}/1/{op}"
        if op == "execute_prior":
            if prior is None:
                raise ValueError("未取得撤回前的计划")
            route = f"/api/advisor/{pid}/1/execute"
            body = prior
        if op == "revoke":
            route = f"/api/studio/{pid}/1/run/v102"
        if op == "evidence" and body["op"] == "quote":
            sheet = body["sheet"].copy()
            sheet["expires"] = int(time.time()) + sheet.pop("ttl")
            body = {**body, "sheet": sheet}
        t = time.perf_counter_ns()
        r = http.post(route, json=body)
        elapsed = (time.perf_counter_ns() - t) // 1000
        result = r.json()
        got = {"http": r.status_code}
        if op == "plan" and r.is_success:
            if prior is None:
                prior = {"body": body, "token": result["token"]}
            got.update(
                status=result["status"],
                steps=[v["id"] for v in result["steps"]],
                options=[v["id"] for v in result["options"]],
                excluded=result["excluded"],
                reason=result["reason"],
                total=result.get("decision", {}).get("total"),
            )
        elif not r.is_success:
            got.update(reason=str(result.get("detail", "")))
        elif op == "evidence":
            got.update(dispatched=result.get("dispatched"))
        expect = action["expect"]
        if expect.get("save_options"):
            original = got.get("options")
        rows.append(
            {
                "id": case["id"],
                "seq": seq,
                "project": action["project"],
                "op": op,
                "observed": got,
                "expected": expect,
                "errors": check(expect, got, original),
                "request_us": elapsed,
            }
        )
    return rows


def replay(path, sha, dest):
    frozen = read_corpus(path, sha)
    dest.mkdir(mode=0o700)
    from fastapi.testclient import TestClient

    from frametrace.advisor import router
    from frametrace.app import create_app

    rows = []
    with (
        tempfile.TemporaryDirectory(prefix="quality-") as tmp,
        patch.dict(os.environ, FT_DEMO_BUILDS="manual", FT_ADVISOR_EMBED="0"),
        TestClient(create_app(Path(tmp)), headers={"x-frametrace": "local"}) as http,
    ):
        for case in frozen["cases"]:
            rows.extend(evaluate(http, case))

    errors = [r for r in rows if r["errors"]]
    failed = {r["id"] for r in errors}
    times = sorted(r["request_us"] for r in rows if r["op"] == "plan")
    source = Path(router.__file__).resolve().parent
    report = {
        "synthetic": True,
        "independent_acceptance": False,
        "corpus_sha256": sha,
        "source": {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(source.glob("*.py"))
        },
        "scope_groups": frozen["groups"],
        "scope_failed": sum(s.startswith("scope-") for s in failed),
        "failed_cases": sorted(failed),
        "cases": len(frozen["cases"]),
        "requests": dict(Counter(r["op"] for r in rows)),
        "failed_requests": len(errors),
        "plan_p95_us": times[(95 * len(times) - 1) // 100],
    }
    (dest / "transcript.jsonl").write_bytes(b"".join(map(encoded, rows)))
    for f, data in [("errors", errors), ("summary", report)]:
        (dest / f"{f}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("corpus", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)
    if not (args.out or args.sha256):
        print(freeze(args.corpus))
        return 0
    if not args.out or not args.sha256:
        parser.error("复测须同时传 --out 和 --sha256")
    result = replay(args.corpus, args.sha256, args.out)
    print(json.dumps(result, ensure_ascii=False))
    return 2 if result["failed_requests"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
