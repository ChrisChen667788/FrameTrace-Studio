"""Run both workshop tools against the same registered example as the circuit engine."""

import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from frametrace.advisor import circuit
from frametrace.advisor.plant import ACTIONS
from frametrace.studio_ops import n026, v108


@pytest.fixture
def sample(tmp_path):
    flow = deepcopy(ACTIONS["plant_circuit"]["example"])
    topology = {"ports": [], "edges": []}
    drawing = {"ports": [], "routes": [], "walls": []}
    # One inlet and outlet per station. The return occupies its own y=30 mm lane.
    for i, station in enumerate(flow["stages"]):
        for k, direction in (("in", -1), ("out", 1)):
            name = f"{station}-{k}"
            topology["ports"].append(
                {"id": name, "dir": k, "medium": "矿浆", "zone": "A"}
            )
            drawing["ports"].append(
                {
                    "id": name,
                    "kind": k,
                    "medium": "矿浆",
                    "point": [100 * i + direction * 10, 0],
                }
            )
    for name, k, x in (("separator-return", "out", 90), ("mill-return", "in", 10)):
        topology["ports"].append(
            {"id": name, "dir": k, "medium": "矿浆", "zone": "B" if k == "in" else "A"}
        )
        drawing["ports"].append(
            {"id": name, "kind": k, "medium": "矿浆", "point": [x, 30]}
        )
    for cue in circuit.cues(flow):
        main = cue["kind"] == "main"
        start = cue["from"] + ("-out" if main else "-return")
        end = cue["to"] + ("-in" if main else "-return")
        topology["edges"].append(
            {"start": start, "end": end, "permit": "" if main else "DEMO-01"}
        )
        drawing["routes"].append(
            {
                "shot": "S01",
                "id": cue["key"],
                "part": "pipe",
                "start": start,
                "end": end,
                "vector": [1 if main else -1, 0],
            }
        )
    return SimpleNamespace(out=tmp_path), flow, topology, drawing


def test_ports_and_section_agree_on_all_arrows(sample):
    ctx, flow, top, section = sample
    assert circuit.analyze(flow)["valid_loops"] == [["separator", "mill"]]
    graph = v108.run(ctx, top)
    paths = n026.run(ctx, section)
    assert not graph["warnings"]
    edges = json.loads((ctx.out / "edges.json").read_bytes())
    report = json.loads((ctx.out / "flow-map.json").read_bytes())
    assert edges == graph["rows"] and report == {"data": section, "rows": paths["rows"]}
    assert [(row["起点"], row["终点"]) for row in edges] == [
        ("mill-out", "separator-in"),
        ("separator-out", "mix-in"),
        ("mix-out", "float-in"),
        ("separator-return", "mill-return"),
    ]
    assert [row["长度"] for row in paths["rows"]] == [80] * 4
    assert paths["warnings"] == ["仅校验所列直线段和禁入矩形。"]


@pytest.mark.parametrize("fault", ["reverse", "unknown", "medium"])
def test_return_port_miswiring(sample, fault):
    ctx, flow, top, section = sample
    if fault == "medium":
        for doc in (top, section):
            doc["ports"][-1]["medium"] = "空气"
    else:
        for edge in (top["edges"][-1], section["routes"][-1]):
            if fault == "reverse":
                edge["start"], edge["end"] = edge["end"], edge["start"]
            else:
                edge["end"] = "unknown"
    if fault == "unknown":
        with pytest.raises(ValueError, match="端口缺失"):
            v108.run(ctx, top)
        assert not (ctx.out / "edges.json").exists()
    else:
        audit = v108.run(ctx, top)
        assert len(audit["warnings"]) == 1
        assert audit["rows"][-1]["检查"] == (
            "箭头方向" if fault == "reverse" else "介质不符"
        )
    with pytest.raises(ValueError, match="缺少端口|流向或介质不一致"):
        n026.run(ctx, section)
    assert not (ctx.out / "flow-map.json").exists()
    # Stage connectivity alone carries no physical port information.
    assert circuit.analyze(flow)["ok"]


@pytest.mark.parametrize("fault", ["arrow", "wall", "axis"])
def test_valid_registration_is_not_physical_clearance(sample, fault):
    ctx, flow, top, section = sample
    assert circuit.analyze(flow)["ok"] and not v108.run(ctx, top)["warnings"]
    if fault == "arrow":
        section["routes"][-1]["vector"] = [1, 0]
        error = "流向或介质不一致"
    elif fault == "wall":
        section["walls"] = [{"id": "rail", "bounds": [30, 29, 40, 32]}]
        error = "穿过 rail"
    else:
        section["ports"][-1]["axis"] = [-1, 0]
        error = "流向偏离端口外法线"
    with pytest.raises(ValueError, match=error):
        n026.run(ctx, section)
    assert not (ctx.out / "flow-map.json").exists()


def test_zone_permit_is_a_warning_only(sample):
    ctx, _, top, section = sample
    top["edges"][-1]["permit"] = " "
    check = v108.run(ctx, top)
    assert check["warnings"] == ["separator-return → mill-return · 缺少穿区依据"]
    assert len(n026.run(ctx, section)["rows"]) == 4


def test_local_port_checks_do_not_prove_loop_closure(sample):
    ctx, flow, top, section = sample
    flow["recycle"].clear()
    top["edges"].pop()
    section["routes"].pop()
    assert not v108.run(ctx, top)["warnings"]
    assert len(n026.run(ctx, section)["rows"]) == 3
    assert circuit.analyze(flow)["missing_recycle"]
    with pytest.raises(ValueError, match="返料闭路"):
        circuit.render(flow)
