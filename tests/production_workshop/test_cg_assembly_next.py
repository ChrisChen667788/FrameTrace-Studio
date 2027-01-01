"""751–800 independent development probes. No commercial certification is granted here."""

import csv
import io
import json

import pytest

from frametrace import cg_assembly_next_check as ck
from frametrace import cg_assembly_next_handoff as hb
from frametrace import cg_assembly_next_reopen as re
from frametrace import cg_assembly_next_view as vw
from frametrace.cg_assembly_next import COLUMNS, Scene, fixture, parse_bom, pose
from frametrace.fusion import sha
from tools.cg_assembly_next import execute, query


@pytest.fixture
def scene():
    return Scene(fixture(3, 2))


def move(name, x, y=0, z=0):
    return {"op": "move", "id": name, "local": pose([x, y, z])}


def change(scene, *ops, revision="R2"):
    return re.edit(
        scene, {"base": scene.pin, "revision": revision, "operations": list(ops)}
    )


def test_v751_csv_import(tmp_path):
    raw = (",".join(COLUMNS) + "\nroot,,,0,0,0,0,0,0\nA,root,p0,1,2,3,0,0,90\n").encode(
        "utf-8-sig"
    )
    (tmp_path / "assembly.csv").write_bytes(raw)
    d = fixture(1, 1)
    del d["nodes"]
    (tmp_path / "defs.json").write_text(json.dumps(d))
    result = execute(
        {"action": "csv", "csv": "assembly.csv", "catalog": "defs.json"},
        tmp_path,
        tmp_path / "out",
    )
    assert result["instances"] == 1
    with pytest.raises(ValueError):
        parse_bom(raw.replace(b"1,2,3", b"nan,2,3"))


def test_v752_unit_catalog():
    d = fixture(1, 1)
    d["parts"][0].update(unit="in", size=[1, 2, 3])
    assert Scene(d).parts["p0"]["mm"] == pytest.approx([25.4, 50.8, 76.2])
    d["parts"][0]["unit"] = "degrees"
    with pytest.raises(ValueError):
        Scene(d)


def test_v753_parent_chain():
    d = fixture(2, 2)
    for n in d["nodes"]:
        if n["id"] == "rack0":
            n["parent"] = "rack1"
        if n["id"] == "rack1":
            n["parent"] = "rack0"
    with pytest.raises(ValueError):
        Scene(d)
    d = fixture(1, 1)
    d["nodes"][-1]["parent"] = "unknown"
    with pytest.raises(ValueError):
        Scene(d)


def test_v754_compose_rotations():
    d = fixture(2, 1)
    d["nodes"][1]["local"] = pose([1, 2, 3], [0, 0, 90])
    assert Scene(d).bodies["piece1"].center == pytest.approx((1, 42, 3))
    d["nodes"][1]["local"][0][1] *= -1
    with pytest.raises(ValueError):
        Scene(d)


def test_v755_convert_datum():
    d = fixture(2, 2, True)
    d["nodes"][1]["local"] = pose([2, 3, 4], [10, 12, 15])
    s = Scene(d)
    p = [1, -3, 7]
    q = s.relative("piece1", "piece3", p)
    assert q != tuple(p)
    assert s.relative("piece3", "piece1", list(q)) == pytest.approx(p)


def test_v756_rotated_bounds():
    d = fixture(1, 1)
    d["nodes"][2]["local"] = pose([1, 2, 3], [0, 0, 90])
    s = Scene(d)
    assert s.bounds["root"] == pytest.approx([-6, -6, -1, 8, 10, 7])
    assert s.bounds["rack0"] == s.bounds["piece0"]


def test_v757_subassembly_quantity(scene):
    assert scene.bom("rack0")[0]["quantity"] == 3
    assert scene.bom("root")[0]["quantity"] == 6
    assert Scene(fixture(2, 1, True)).bom("root")[1]["part"] == "p1"


def test_v758_weighted_centroid():
    d = fixture(2, 1, True)
    d["parts"][1]["mass_kg"] = 0.3
    mass, c = Scene(d).mass("root")
    assert mass == pytest.approx(0.4) and c == pytest.approx([30, 0, 0])


def test_v759_parallel_axis():
    scene = Scene(fixture(2, 1))
    ix = scene.inertia("root")
    assert ix[0][0] == pytest.approx(0.2 * (14**2 + 8**2) / 12)
    assert ix[1][1] == pytest.approx(0.2 * ((16**2 + 8**2) / 12 + 20**2))
    assert ix[1][0] == ix[0][1] == 0


def test_v760_revision_conflict():
    d = fixture(2, 1, True)
    d["parts"][1].update(drawing="D0", revision="A2")
    assert Scene(d).conflicts() == {"D0": ["A2", "R1"]}
    d["parts"][1]["drawing"] = "D1"
    assert not Scene(d).conflicts()


def test_v761_broad_phase(scene):
    s = change(scene, move("piece1", 16), move("piece2", 0, 0, 100))
    pairs, complete, spent = ck.broad(s.bodies.values())
    assert pairs == [("piece0", "piece1")] and complete and spent < 15


def test_v762_sat_skew():
    d = fixture(2, 1)
    d["parts"][0]["size"] = [40, 2, 2]
    d["nodes"][2]["local"] = pose([0, 0, 0], [0, 0, 45])
    d["nodes"][3]["local"] = pose([0, 5, 0], [0, 0, 45])
    s = Scene(d)
    assert ck.clashes(s)["candidates"] == 1 and not ck.clashes(s)["issues"]
    assert ck.clashes(s, 2)["issues"][0]["state"] == "unresolved"


def test_v763_truncated_not_clear(scene):
    s = change(scene, move("piece1", 0), move("piece2", 0))
    assert not ck.clashes(s, max_pairs=1)["complete"]
    assert not ck.clashes(s, budget=1)["complete"]
    assert len(ck.clashes(s)["issues"]) == 3


def test_v764_tunneling(scene):
    answer = query(
        scene,
        {
            "operation": "motion",
            "options": {
                "a": "piece0",
                "b": "piece1",
                "da": [80, 0, 0],
                "db": [0, 0, 0],
            },
        },
    )
    assert answer["result"]["interval"] == pytest.approx([0.3, 0.7])
    assert (
        ck.travel(scene.bodies["piece0"], scene.bodies["piece1"], [1, 2, 3], [1, 2, 3])[
            "state"
        ]
        == "separated"
    )


def test_v765_local_mating_axes(scene):
    r = ck.alignment(
        scene, ["piece0", [0, 0, 0], [1, 0, 0]], ["piece1", [2, 3, 4], [0, 1, 0]]
    )
    assert r == {"acute_deg": 90, "lateral_mm": 5, "axial_mm": 42}


def test_v766_fit_interval():
    assert ck.fit([8, 9], [8.99, 9.01]) == {
        "state": "transition",
        "radial_mm": [-0.005, 0.505],
    }
    assert ck.fit([2, 3], [1, 1.5])["state"] == "interference"
    with pytest.raises(ValueError):
        ck.fit([2, 1], [3, 4])


def test_v767_connected_issues():
    edges = [{"pair": list(pair)} for pair in ["ab", "cd", "de", "bc", "fg"]]
    assert ck.clusters(edges) == [list("abcde"), list("fg")]


def test_v768_clash_history(scene):
    a = ck.clashes(change(scene, move("piece1", 16)))
    b = ck.clashes(change(scene, move("piece1", 15)))
    assert ck.changes(a, b)["changed"] == [[["piece0", "piece1"], "touch", "overlap"]]
    assert ck.changes(a, ck.clashes(scene))["resolved"] == [("piece0", "piece1")]
    with pytest.raises(ValueError):
        ck.changes(a, b | {"complete": False})


def test_v769_signed_stack():
    r = ck.chain([[40, -0.02, 0.01, 1], [30, -0.1, 0.05, -1]])
    assert r == {"nominal_mm": 10, "range_mm": [9.93, 10.11]}
    with pytest.raises(ValueError):
        ck.chain([[2, -1, 1, 0]])


def test_v770_face_seat(scene):
    assert ck.seat(scene, "piece0", "piece4", [1, 0, 0]) == {
        "face_gap_mm": 24,
        "center_offset_mm": 40,
    }
    assert ck.seat(scene, "piece0", "piece1", [-1, 0, 0])["face_gap_mm"] == -56


def test_v771_obb_ray():
    d = fixture(1, 1)
    d["nodes"][-1]["local"] = pose([0, 0, 0], [0, 0, 45])
    b = Scene(d).bodies["piece0"]
    assert vw.hit(b, [0, 0, 0], [0, 0, 2]) == (0, 4)
    assert vw.hit(b, [9, 9, 40], [0, 0, -1]) is None


def test_v772_spatial_index():
    s = Scene(fixture(20, 20, True))
    picker = vw.Picker(s)
    for b in ("piece19", "piece100", "piece236", "piece392"):
        x, y, _ = s.bodies[b].center
        r = picker.query([x, y, 40], [0, 0, -1])
        assert r["hits"][0]["id"] == b and r["tested"] < 40


def test_v773_isolate_hidden(scene):
    assert vw.visible(scene, "rack0", ["piece2"]) == ["piece0", "piece1"]
    assert not vw.visible(scene, "rack1", ["root"])
    assert vw.Picker(scene).query([0, 0, 40], [0, 0, -1], include=set())["hits"] == []


def test_v774_pick_stack(scene):
    picker = vw.Picker(change(scene, move("piece1", 0), move("piece2", 0, 0, -20)))
    r = picker.query([0, 0, 40], [0, 0, -1], limit=2)
    assert (
        r["ambiguous"]
        and r["truncated"]
        and [h["id"] for h in r["hits"]] == ["piece0", "piece1"]
    )


def test_v775_box_window(scene):
    assert vw.window(scene, [8, -5, -1], [32, 5, 1]) == ["piece0", "piece1"]
    with pytest.raises(ValueError):
        vw.window(scene, [8, -5, 2], [32, 5, 1])


def test_v776_non_destructive_explode(scene):
    p = vw.explode(scene, "root", 10)
    assert p["piece0"] == (0, -10, 0) and p["piece5"] == (80, 50, 0)
    assert scene.bodies["piece0"].center == (0, 0, 0)


def test_v777_detail_hysteresis(scene):
    b = scene.bodies["piece0"]
    assert vw.lod(b, 560, 1000, "full") == "full"
    assert vw.lod(b, 560, 1000, "proxy") == "proxy"
    assert vw.lod(b, 1e7, 1000, pinned=True) == "full"


def test_v778_ordered_cut(scene):
    b = scene.bodies["piece0"]
    points = vw.section(b, [1, 1, 1], 0)
    assert len(points) == 6 and all(abs(sum(x)) < 1e-9 for x in points)
    assert not vw.section(b, [1, 0, 0], 10)
    with pytest.raises(ValueError):
        vw.section(b, [1, 1, 0], 15 / 2**0.5)


def test_v779_orbit_ray(scene):
    camera = vw.Camera([400, -300, 500], [10, 10, 0], [0, 0, 1], 8)
    px = camera.project(scene.bodies["piece4"].center)
    assert vw.Picker(scene).query(*camera.ray(*px))["hits"][0]["id"] == "piece4"
    with pytest.raises(ValueError):
        camera.project([800, -600, 1000])


def test_v780_equal_face_workload():
    a, b = (vw.benchmark(6, 4, x) for x in (False, True))
    assert [a["parts"], b["parts"]] == [1, 24]
    assert a["triangles_equivalent"] == b["triangles_equivalent"] == 288
    assert a["accuracy"] == b["accuracy"] == 1 and a["display_latency_ms"] is None


def test_v781_transaction(scene):
    with pytest.raises(ValueError):
        re.edit(
            scene,
            {"base": "0" * 64, "revision": "R2", "operations": [move("piece0", 10)]},
        )
    with pytest.raises(ValueError):
        change(scene, move("piece0", 10), move("piece0", 20))
    assert scene.bodies["piece0"].center == (0, 0, 0)


def test_v782_reparent_world_pose(scene):
    relocated = change(scene, {"op": "reparent", "id": "piece0", "parent": "rack1"})
    assert relocated.nodes["piece0"]["local"][1][3] == -40
    assert relocated.bodies["piece0"].center == scene.bodies["piece0"].center
    with pytest.raises(ValueError):
        change(scene, {"op": "reparent", "id": "rack0", "parent": "piece0"})


def test_v783_clone_pattern(scene):
    clone = {
        "op": "clone",
        "id": "rack1",
        "parent": "root",
        "prefix": "spare",
        "local": pose([0, 80, 0]),
    }
    new = change(scene, clone)
    assert new.nodes["spare_piece4"]["parent"] == "spare_rack1"
    assert new.bodies["spare_piece4"].center == (40, 80, 0)
    assert new.bom("root")[0]["quantity"] == 9
    with pytest.raises(ValueError):
        change(scene, clone, clone)


def test_v784_delete_selection(scene):
    new = change(scene, {"op": "remove", "id": "rack0"})
    assert re.rebind(scene, new, "piece0") == {"state": "removed", "selected": None}
    assert len(new.bodies) == 3 and len(scene.bodies) == 6
    with pytest.raises(ValueError):
        change(scene, {"op": "remove", "id": "root"})


def test_v785_part_replacement():
    d = fixture(2, 2, True)
    s = Scene(d)
    replacement = d["parts"][0] | {"size": [11, 12, 13], "revision": "B"}
    new = change(s, {"op": "part", "id": "p0", "replacement": replacement})
    assert new.bodies["piece0"].half == (5.5, 6, 6.5)
    assert re.rebind(s, new, "piece0")["state"] == "revision_changed"
    assert s.bodies["piece3"] is new.bodies["piece3"]


def test_v786_invalidation(scene):
    moved = change(scene, move("rack0", 0, 50))
    delta = re.delta(scene, moved)
    assert delta["edited"] == ["rack0"] and len(delta["dirty"]) == 4
    assert set(delta["moved"].values()) == {50}
    assert moved.bounds == Scene(moved.data).bounds
    assert (
        moved.bodies["piece3"] is scene.bodies["piece3"]
        and moved.bodies["piece0"] is not scene.bodies["piece0"]
    )


def test_v787_shared_blocks(tmp_path):
    s = Scene(fixture(20, 5))
    a = re.freeze(tmp_path, s)
    b = re.freeze(tmp_path, change(s, move("piece1", 45)))
    assert a["created"] == 3 and b["reused"] == 2 and b["created"] == 1
    assert re.restore(tmp_path, s.pin).matrices == s.matrices


def test_v788_restore_tampering(tmp_path, scene):
    re.freeze(tmp_path, scene)
    block = next(tmp_path.glob("*.block"))
    block.write_text('[{"fake":1}]')
    with pytest.raises(ValueError, match="块摘要"):
        re.restore(tmp_path, scene.pin)
    with pytest.raises(ValueError):
        re.restore(tmp_path, "../x")


def test_v789_rollback_is_new_revision(tmp_path, scene):
    re.freeze(tmp_path, scene)
    new = change(scene, move("piece1", 22))
    fixed = re.rollback(new, tmp_path, scene.pin, "R3")
    assert fixed.bounds == scene.bounds and fixed.pin != scene.pin
    assert new.bodies["piece1"].center == (22, 0, 0)
    with pytest.raises(ValueError):
        re.rollback(new, tmp_path, scene.pin, "R1")


def test_v790_merge_conflicts(scene):
    a = change(scene, move("piece1", 5))
    b = change(scene, move("piece2", 30), revision="B")
    m = re.merge(scene, a, b, "R3")
    assert [m.bodies[k].center[0] for k in ("piece1", "piece2")] == [5, 30]
    with pytest.raises(ValueError, match="冲突"):
        re.merge(scene, a, change(scene, move("piece1", 7)), "R4")


def form():
    return {
        "author": "builder",
        "reviewer": "inspect",
        "drawing_sha256": "a" * 64,
        "inspection_sha256": "a" * 64,
        "features": [{"id": "F", "lower_mm": 9.95, "upper_mm": 10.05}],
        "readings": [
            {
                "id": "F",
                "measured_mm": 10.04,
                "uncertainty_mm": 0.01,
                "certificate": "CAL",
            }
        ],
    }


def test_v791_measurement_guard():
    f = form()
    assert hb.guarded(f)["features"][0]["margin_mm"] == 0
    f["readings"][0]["uncertainty_mm"] = 0.02
    assert hb.guarded(f)["features"][0]["assessment"] == "overlap"
    assert not hb.guarded(f)["ready_for_review"]
    f["readings"][0]["measured_mm"] = 10.2
    assert hb.guarded(f)["features"][0]["assessment"] == "outside"


def test_v792_roles():
    roles = {"author": "Alice", "inspector": "Ben", "reviewer": "Carol"}
    assert hb.independent(roles)
    assert not hb.independent(roles | {"reviewer": "ＡLICE"})
    assert not hb.independent(roles | {"reviewer": "ben"})


def test_v793_source_bytes(tmp_path):
    original = tmp_path / "cert.csv"
    original.write_text("id,rev\nA,R1")
    row = {"id": "A", "file": "cert.csv", "sha256": sha(original)}
    assert hb.documents(tmp_path, [row]) == {"A": row["sha256"]}
    original.write_text("changed")
    with pytest.raises(ValueError):
        hb.documents(tmp_path, [row])
    with pytest.raises(ValueError):
        hb.documents(tmp_path, [row | {"file": "../secret.csv"}])


def test_v794_calibration_interval():
    cert = [{"id": "A", "start": "2026-01-01", "end": "2026-02-01"}]
    assert hb.cert_window(cert, {"A", "B"}, "2026-01-31") == {"B": "missing"}
    assert hb.cert_window(cert, {"A"}, "2026-02-02") == {"A": "expired"}
    assert hb.cert_window(cert, {"A"}, "2025-12-31") == {"A": "early"}


def packet(scene, folder):
    drawing = folder / "drawing.csv"
    drawing.write_text("name,revision\nmock,R1")
    pin = sha(drawing)
    body = form() | {"drawing_sha256": pin, "inspection_sha256": pin}
    day = "2026-01-12"
    (folder / "records.json").write_text(
        json.dumps(
            {
                "scene": scene.pin,
                "drawing": pin,
                "inspector": "metrologist",
                "on": day,
                "readings": body["readings"],
            }
        )
    )
    (folder / "lab.csv").write_text("fixture only")
    docs = [
        {"id": id_, "file": name, "sha256": sha(folder / name)}
        for id_, name in [
            ("drawing", "drawing.csv"),
            ("measurements", "records.json"),
            ("CAL", "lab.csv"),
        ]
    ]
    return {
        "scene": scene.pin,
        "form": body,
        "reviewer_roles": {
            "author": "builder",
            "reviewer": "inspect",
            "inspector": "metrologist",
        },
        "on": day,
        "certificates": [{"id": "CAL", "start": "2026-01-01", "end": "2026-02-01"}],
        "documents": docs,
    }


def test_v795_measurement_original(scene, tmp_path):
    d = packet(scene, tmp_path)
    proof = hb.evidence(scene, d, tmp_path)
    assert (
        proof["checklist_complete"]
        and not proof["certificate_verified"]
        and not proof["signed_off"]
    )
    with pytest.raises(ValueError):
        hb.evidence(change(scene, move("piece1", 2)), d, tmp_path)
    d["form"]["readings"][0]["measured_mm"] = 10
    with pytest.raises(ValueError, match="原始量测"):
        hb.evidence(scene, d, tmp_path)


def test_v796_independent_tiers(scene, tmp_path):
    p = hb.evidence(scene, packet(scene, tmp_path), tmp_path)
    result = hb.tiers(scene, p)
    assert (
        result["appearance"]["state"] == "blocked"
        and result["engineering"]["state"] == "human_review"
    )
    assert result["manufacturing"]["pending"] == ["external_certification_required"]
    assert all(not row["approved"] for row in result.values())
    assert (
        "envelope_contacts"
        in hb.tiers(change(scene, move("piece1", 0)), p)["engineering"]["pending"]
    )


def test_v797_purchasing_csv(scene):
    rows = list(csv.DictReader(io.StringIO(hb.bom_csv(scene).decode("utf-8-sig"))))
    assert rows == [
        {
            "part": "p0",
            "drawing": "D0",
            "revision": "R1",
            "material": "steel",
            "quantity": "6",
            "mass_kg": "0.6",
        }
    ]


def test_v798_package_scope(scene, tmp_path):
    dest = tmp_path / "delivery"
    pin = hb.bundle(scene, dest)
    assert pin == sha(dest / "manifest.json")
    assert {p.name for p in dest.iterdir()} == {
        "scene.json",
        "summary.json",
        "bom.csv",
        "manifest.json",
    }
    with pytest.raises(FileExistsError):
        hb.bundle(scene, dest)
    (dest / "private.txt").write_text("extra")
    with pytest.raises(ValueError):
        hb.reopen(dest, pin)


def test_v799_independent_rebuild(scene, tmp_path):
    dest = tmp_path / "delivery"
    pin = hb.bundle(scene, dest)
    assert hb.reopen(dest, pin).pin == scene.pin
    summary = dest / "summary.json"
    summary.write_text(json.dumps(hb.report(scene) | {"mass_kg": 0}))
    m = dest / "manifest.json"
    doc = json.loads(m.read_text())
    doc["files"]["summary.json"] = sha(summary)
    m.write_text(json.dumps(doc))
    with pytest.raises(ValueError, match="复算"):
        hb.reopen(dest, sha(m))


def test_v800_feedback_binding(scene, tmp_path):
    pin = hb.bundle(scene, tmp_path / "delivery")
    packet = {
        "bundle": pin,
        "scene": scene.pin,
        "author": "A",
        "reviewer": "B",
        "findings": [
            {
                "id": "F1",
                "instance": "piece2",
                "tier": "engineering",
                "severity": "block",
                "note": "check fit",
            }
        ],
    }
    result = hb.handback(scene, pin, packet)
    assert (
        result["blocking"] == 1
        and result["findings"][0]["dependency"] == scene.keys["piece2"]
    )
    assert not result["independent_acceptance"]
    for bad in (
        {"scene": "b" * 64},
        {"reviewer": "a"},
        {"bundle": "0" * 64},
        {"signed_off": True},
    ):
        with pytest.raises(ValueError):
            hb.handback(scene, pin, packet | bad)
