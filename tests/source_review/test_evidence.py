"""Run via PYTHONPATH=. python tests/source_review/test_evidence.py for a JSON trace."""

import json
import sqlite3
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from frametrace.app import create_app
from frametrace.source_review import review
from frametrace.studio_ops.v102 import prepare

NEGATIVE = json.loads(
    Path(__file__).with_name("misattributions.json").read_text(encoding="utf-8")
)
TARGET = {"equipment": "P01", "revision": "R2"}
CLAIM = {
    "id": "C1",
    "claim": "installed",
    "refs": ["A1"],
    "text": "演示矿区已安装该设备。",
}
DISPLAY = {"scope": "允许展示", "until": "2099-12-31", "pid": "demo"}


EXCERPTS = {
    "analogue": "同型号机理图，滤段示意气流通过路径，仅供机理讲解。",
    "vendor": "产品说明书，风扇带动空气流动。",
    "site": "现场外观照片，蓝色机壳，未拆盖。",
    "drawing": "图纸设计为圆法兰，尚无安装记录。",
    "asbuilt": "竣工剖面图显示内部两条管线。",
    "inspection": "开盖检查记录，一只阀门位于内部。",
    "measurement": "工况记录，现场测温 30 ℃。",
    "nameplate": "设备铭牌，额定功率 3 kW。",
    "acceptance": "演示矿区交接记录，设备已就位并完成安装。",
}


def raw(source):
    return f"合成演示页一\f合成演示页二\n来源类别 {source['kind']}\n{source['equipment']} 修订 {source['revision']} · {EXCERPTS[source['kind']]}"


def source_for(kind="acceptance", key="A1", **options):
    source = TARGET | {"id": key, "kind": kind, "page": 2, "line": 3} | options
    source.setdefault("sha256", sha256(raw(source).encode()).hexdigest())
    return source


def db_connect():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    return db


def grant(db, source, **values):
    prepare(db)
    db.execute(
        "INSERT INTO rights_log(sha,scope,until,proof,pid) VALUES(:sha,:scope,:until,'合成记录',:pid)",
        DISPLAY | values | {"sha": source["sha256"]},
    )


def check(db, sources, claims=None):
    data = TARGET | {
        "sources": sources,
        "claims": claims if claims is not None else [CLAIM],
    }
    before = db.total_changes
    report = review(db, "demo", data)
    assert before == db.total_changes
    assert not any(report[k] for k in ("verified", "sent", "manufacturing_approved"))
    return report


def negative_result(case):
    source = source_for(**case.get("source", {}))
    claim = CLAIM | case.get("claim", {})
    access = DISPLAY | case.get("access", {})
    with closing(db_connect()) as db:
        if source["sha256"]:
            grant(db, source)
            if "access" in case:
                grant(db, source, **access)
        report = check(db, [source], [claim])
    (row,) = report["claims"]
    assert report["state"] == "blocked" and not report["markdown"]
    assert (
        not row["accepted"] and not row["anchors"] and row["rejected"] == claim["refs"]
    )
    assert [i["code"] for i in row["issues"]] == [case["issue"]]
    return {
        "id": case["id"],
        "expected": case["issue"],
        "target": TARGET,
        "source": source,
        "raw": raw(source),
        "claim": claim,
        "access": access if source["sha256"] else None,
        "result": report,
    }


@pytest.mark.parametrize("case", NEGATIVE, ids=lambda c: c["id"])
def test_bad_attribution(case):
    negative_result(case)


GOOD = [
    ("site", "exterior", "机壳为蓝色。"),
    ("acceptance", "installed", "已安装该设备。"),
    ("asbuilt", "internal", "内部设有两条管线。"),
    ("inspection", "internal", "内部装有一只阀门。"),
    ("measurement", "parameter", "实测温度为 30 ℃。"),
    ("nameplate", "parameter", "标称功率为 3 kW。"),
    ("analogue", "principle", "气流经过过滤单元。"),
    ("vendor", "principle", "风扇推动空气流动。"),
    ("drawing", "design", "设计图采用圆形法兰。"),
]


def positive_result():
    sources = []
    claims = []
    with closing(db_connect()) as db:
        for i, (kind, claim, text) in enumerate(GOOD, 1):
            source = source_for(kind, f"A{i}")
            grant(db, source)
            sources.append(source)
            claims.append(
                {"id": f"C{i}", "claim": claim, "text": text, "refs": [source["id"]]}
            )
        report = check(db, sources, claims)
    assert report["state"] == "review" and len(report["claims"]) == len(GOOD)
    draft = report["markdown"]
    assert draft.count("原理示意") == 2 and "待人工核对" in draft
    for row, source, claim in zip(report["claims"], sources, claims, strict=True):
        assert (
            row["accepted"] == claim["refs"]
            and not row["issues"]
            and not row["rejected"]
        )
        assert row["illustrative"] == (claim["claim"] == "principle")
        assert source["sha256"] in draft and claim["text"] in draft
        assert "第 2 页第 3 行" in draft and row["anchors"][0]["kind"] == source["kind"]
    return {
        "sources": sources,
        "raw": {s["id"]: raw(s) for s in sources},
        "claims": claims,
        "result": report,
    }


def test_review_draft_with_page_anchors():
    positive_result()


def test_mixed_and_conflicting_attribution():
    first = source_for()
    other = source_for("analogue", "A2")
    with closing(db_connect()) as db:
        grant(db, first)
        grant(db, other)
        report = check(db, [first, other], [CLAIM | {"refs": ["A1", "A2"]}])
        (row,) = report["claims"]
        assert report["state"] == "blocked" and not report["markdown"]
        assert row["accepted"] == ["A1"] and row["rejected"] == ["A2"]
        other["sha256"] = first["sha256"]
        report = check(db, [first, other])
        assert report["claims"][0]["issues"][0]["code"] == "conflict"


def test_no_implicit_grant_or_permission_table_and_live_recheck():
    source = source_for()
    with closing(db_connect()) as db:
        assert check(db, [source])["state"] == "blocked"
        assert not db.execute(
            "SELECT 1 FROM sqlite_master WHERE name='rights_log'"
        ).fetchone()
        grant(db, source, until=date.today().isoformat())
        assert check(db, [source])["state"] == "review"
        grant(db, source, scope="撤回", until="")
        assert check(db, [source])["state"] == "blocked"


@pytest.mark.parametrize(
    "options",
    [
        {"verified": True},
        {"kind": "unknown"},
        {"sha256": "bad"},
        {"until": "2030-02-31"},
        {"id": "../other"},
    ],
)
def test_fail_closed(options):
    with closing(db_connect()) as db, pytest.raises(ValueError):
        check(db, [source_for() | options])


def test_local_api(tmp_path, monkeypatch):
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        project = client.get("/api/projects").json()[0]
        path = "/api/director/{pid}/{v}/evidence".format(**project)
        data = client.get(path + "/sample").json()
        response = client.post(path, json=data)
        assert response.status_code == 200 and response.json()["state"] == "blocked"
        assert client.post(path, json=data | {"verified": True}).status_code == 422
        assert (
            client.post(
                path, json=data, headers={"sec-fetch-site": "cross-site"}
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/director/{project['pid']}/0/evidence", json=data
            ).status_code
            == 409
        )
        assert (
            client.post("/api/director/missing/1/evidence", json=data).status_code
            == 404
        )

        source = source_for()
        request = TARGET | {"sources": [source], "claims": [CLAIM]}
        studio = "/api/studio/{pid}/{v}/run/v102".format(**project)
        for scope, state in [("允许展示", "review"), ("撤回", "blocked")]:
            response = client.post(
                studio,
                json={
                    "hash": source["sha256"],
                    "action": scope,
                    "until": "2099-01-01",
                    "proof": "合成材料回归",
                },
            )
            assert response.status_code == 200, response.text[:100]
            result = client.post(path, json=request).raise_for_status().json()
            assert result["state"] == state and bool(result["markdown"]) == (
                state == "review"
            )
        client.put(
            "/api/desk/{pid}/archive".format(**project),
            json={"v": project["v"], "archived": True},
        ).raise_for_status()
        assert client.post(path, json=request).status_code == 422
        assert client.get(path + "/sample").status_code == 422


def test_nameplate_cannot_substitute_for_measurement():
    source = source_for("nameplate")
    with closing(db_connect()) as db:
        grant(db, source)
        result = check(
            db,
            [source],
            [CLAIM | {"claim": "parameter", "text": "现场实测功率为 3 kW。"}],
        )
        assert (
            result["state"] == "blocked"
            and result["claims"][0]["issues"][0]["code"] == "grade"
        )


def test_rollback_withdraw_installation_restore_illustration_and_request_evidence(
    tmp_path, monkeypatch
):
    """No project mutation or implied approval when an installation loses evidence."""
    monkeypatch.setenv("FT_DEMO_BUILDS", "manual")
    record = source_for("acceptance")
    diagram = source_for("analogue", "D1")
    drawing = source_for("drawing", "P1")
    principle = CLAIM | {
        "claim": "principle",
        "refs": ["D1"],
        "text": "同型设备的过滤单元允许气流通过。",
    }
    independent = {
        "id": "C2",
        "claim": "design",
        "refs": ["P1"],
        "text": "图纸设计为圆法兰。",
    }
    with TestClient(create_app(tmp_path), headers={"x-frametrace": "local"}) as client:
        project = client.get("/api/projects").raise_for_status().json()[0]
        path = "/api/director/{pid}/{v}/evidence".format(**project)
        studio = "/api/studio/{pid}/{v}/run/v102".format(**project)
        project_path = "/api/p/{pid}".format(**project)
        original = client.get(project_path).raise_for_status().json()["data"]

        def license_event(source, scope):
            client.post(
                studio,
                json={
                    "hash": source["sha256"],
                    "action": scope,
                    "until": "2099-01-01",
                    "proof": "本机合成样件许可回退回归",
                },
            ).raise_for_status()

        def inspect(claim, state):
            data = TARGET | {
                "sources": [record, diagram, drawing],
                "claims": [claim, independent],
            }
            result = client.post(path, json=data).raise_for_status().json()
            assert result["state"] == state
            assert bool(result["markdown"]) == (state == "review")
            assert not any(
                result[k] for k in ("verified", "manufacturing_approved", "sent")
            )
            first, second = result["claims"]
            assert second["accepted"] == ["P1"] and not second["issues"]
            assert not second["illustrative"]
            return first, result["markdown"]

        for source in (record, diagram, drawing):
            license_event(source, "允许展示")
        _, initial = inspect(CLAIM, "review")
        assert CLAIM["text"] in initial and "原理示意" not in initial

        license_event(record, "撤回")
        row, _ = inspect(CLAIM | {"refs": ["A1", "D1"]}, "blocked")
        assert not row["accepted"] and not row["anchors"]
        assert [(i["ref"], i["code"]) for i in row["issues"]] == [
            ("A1", "revoked"),
            ("D1", "analogue"),
        ]
        # Relabelling the unsupported sentence alone must not enable export.
        row, _ = inspect(principle | {"text": CLAIM["text"]}, "blocked")
        assert [i["code"] for i in row["issues"]] == ["text"]

        row, draft = inspect(principle, "review")
        assert row["illustrative"] and row["accepted"] == ["D1"]
        assert draft.count("原理示意") == 1 and "## C1 · 原理示意" in draft
        assert principle["text"] in draft and independent["text"] in draft
        assert CLAIM["text"] not in draft and record["sha256"] not in draft
        assert diagram["sha256"] in draft and "第 2 页第 3 行" in draft

        row, _ = inspect(CLAIM, "blocked")
        assert [i["code"] for i in row["issues"]] == ["revoked"]
        license_event(diagram, "撤回")
        row, _ = inspect(principle, "blocked")
        assert [i["code"] for i in row["issues"]] == ["revoked"]
        license_event(record, "允许展示")
        _, restored = inspect(CLAIM, "review")
        assert restored == initial
        assert client.get(project_path).raise_for_status().json()["data"] == original


@pytest.mark.parametrize(
    "text",
    [
        "演示矿区现场安装了这台设备。",
        "该机已完成安装。",
        "现场实 装了本型号。",
        "这台泵已经安装到位。",
        "设备现已投入运行。",
    ],
)
def test_illustration_cannot_retain_installation_wording(text):
    diagram = source_for("analogue")
    with closing(db_connect()) as db:
        grant(db, diagram)
        result = check(db, [diagram], [CLAIM | {"claim": "principle", "text": text}])
    (row,) = result["claims"]
    assert result["state"] == "blocked" and not result["markdown"]
    assert not row["accepted"] and not row["anchors"]
    assert [issue["code"] for issue in row["issues"]] == ["text"]


def test_drawing_installation_instructions_preserve_spaced_transcript():
    drawing = source_for("drawing")
    sentence = "现场安装步骤以设计图纸中的 A 1 标记为准。"
    with closing(db_connect()) as db:
        grant(db, drawing)
        result = check(db, [drawing], [CLAIM | {"claim": "design", "text": sentence}])
    assert result["state"] == "review" and sentence in result["markdown"]


def test_spaced_measurement_still_requires_a_measurement_record():
    plate = source_for("nameplate")
    with closing(db_connect()) as db:
        grant(db, plate)
        result = check(
            db, [plate], [CLAIM | {"claim": "parameter", "text": "实 测功率为 3 kW。"}]
        )
    assert result["state"] == "blocked" and not result["markdown"]
    assert [i["code"] for i in result["claims"][0]["issues"]] == ["grade"]


if __name__ == "__main__":
    assert len({c["id"] for c in NEGATIVE}) == len(NEGATIVE) == 20
    print(
        json.dumps(
            {
                "synthetic": True,
                "negatives": [negative_result(c) for c in NEGATIVE],
                "controls": positive_result(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
