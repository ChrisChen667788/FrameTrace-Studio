"""Local topology and SVG checks. No independent process or timing acceptance."""

import itertools
import re
from copy import deepcopy
from xml.etree import ElementTree as ET

import pytest

from frametrace.advisor import circuit
from frametrace.advisor.plant import plant_circuit


def chain(count=4):
    stages = [f"工序{i:02}" for i in range(1, count + 1)]
    return {
        "stages": stages,
        "main": [[a, b] for a, b in itertools.pairwise(stages)],
        "recycle": [[stages[-2], stages[0]]] if count > 2 else [[stages[1], stages[0]]],
    }


def to_paths(root):
    return {
        p.get("id"): (p.get("data-kind"), p.get("data-from"), p.get("data-to"))
        for p in root.findall(".//{*}path[@data-from]")
    }


def test_branched_returns_must_have_a_forward_path():
    data = {
        "stages": ["inlet", "A", "B", "last"],
        "main": [["inlet", "A"], ["inlet", "B"], ["A", "last"], ["B", "last"]],
        "recycle": [["B", "A"], ["last", "inlet"]],
    }
    result = plant_circuit(data)
    assert result["broken_loops"] == [["B", "A"]] and result["valid_loops"] == [
        ["last", "inlet"]
    ]
    assert not result["ok"] and not result["disconnected"]
    assert not result["manufacturing_approved"]
    assert result["return_paths"] == [
        {"from": "last", "to": "inlet", "main": ["inlet", "A", "last"]}
    ]
    with pytest.raises(ValueError):
        circuit.render(data)
    data["main"].append(["A", "B"])
    assert plant_circuit(data)["ok"]


def test_disconnected_vs_no_exit_vs_orphan():
    data = {
        "stages": ["start", "dead", "lost", "orphan", "last"],
        "main": [["start", "dead"], ["lost", "last"], ["start", "last"]],
        "recycle": [["last", "start"]],
    }
    result = plant_circuit(data)
    assert not result["ok"] and result["isolated"] == ["orphan"]
    assert result["unreachable"] == ["lost", "orphan"]
    assert result["no_exit"] == ["dead", "orphan"]
    assert result["disconnected"] == ["dead", "lost", "orphan"]
    assert not result["broken_loops"]


@pytest.mark.parametrize(
    "issue", ["duplicate_main", "duplicate_recycle", "wrong", "missing", "broken"]
)
def test_invalid_flow_never_contributes_cues(issue):
    data = chain()
    if issue == "wrong":
        data["main"][0].reverse()
    elif issue == "missing":
        data["recycle"].clear()
    elif issue == "broken":
        data["recycle"][0].reverse()
    else:
        edges = data[issue.removeprefix("duplicate_")]
        edges.append(edges[0].copy())
    frozen = deepcopy(data)
    result = plant_circuit(data)
    assert not result["ok"]
    if issue.startswith("duplicate"):
        assert result["duplicate_edges"] == [edges[0]]
    elif issue == "wrong":
        assert result["wrong_direction"] == [data["main"][0]]
    elif issue == "missing":
        assert result["missing_recycle"]
    else:
        assert result["broken_loops"] == data["recycle"]
    for call in (circuit.cues, circuit.render):
        with pytest.raises(ValueError):
            call(data)
    assert data == frozen


@pytest.mark.parametrize(
    "value",
    [
        {"stages": ["invalid space", "a"]},
        {"stages": ["A", "A"]},
        {"stages": []},
        {"main": [["A", ["broken"]]]},
        {"main": [["工序01", "工序01"]]},
        {"main": [["工序01", "unknown"]]},
        {"main": [["工序01"]]},
        {"recycle": "bad"},
        {"unknown": True},
        {"stages": ["A"] * 101},
    ],
)
def test_reject_malformed_contract(value):
    data = chain() | value
    for call in (plant_circuit, circuit.render, circuit.cues):
        with pytest.raises(ValueError):
            call(data)


def test_ten_edits_on_30_nodes_and_rollback():
    data = chain(30)
    first = circuit.render(data)
    base_nodes = deepcopy(data)
    previous = None
    for i in range(10):
        a, b = data["stages"][28], data["stages"][i + 1]
        data["recycle"] = [[a, b]]
        captions = {(a, b): "底流 · 40.001 kg/s"}
        cues = circuit.cues(data, captions)
        doc = circuit.render(data, captions)
        root = ET.fromstring(doc)
        paths = to_paths(root)
        assert len(paths) == len(cues) == 30
        assert paths == {r["key"]: (r["kind"], r["from"], r["to"]) for r in cues}
        assert set(paths) == {
            use.get("{http://www.w3.org/1999/xlink}href")[1:]
            for use in root.findall(".//{*}use")
        }
        back = cues[-1]
        assert paths[back["key"]] == ("recycle", a, b)
        assert (
            a in back["spoken"]
            and b in back["spoken"]
            and captions[a, b] in back["spoken"]
        )
        assert f"{a} → {b}" in back["screen"]
        legend = root.find(f".//{{*}}g[@data-edge='{back['key']}']")
        assert "".join(legend.itertext()) == back["screen"]
        assert (
            root.find(".//{*}g[@id='recycle']").get("marker-end") == "url(#tip-recycle)"
        )
        assert (
            plant_circuit(data)["return_paths"][0]["main"] == data["stages"][i + 1 : 29]
        )
        if previous:
            assert previous["key"] not in doc and previous["screen"] not in doc
            with pytest.raises(ValueError, match="重新绑定"):
                circuit.render(data, {(previous["from"], previous["to"]): "obsolete"})
        previous = back
    assert circuit.render(base_nodes) == first


@pytest.mark.parametrize("animated", [False, True])
def test_background_change_preserves_typed_figures(animated):
    data = chain()
    captions = {
        tuple(data["recycle"][0]): "底流 · 40.000000091 kg/s",
        tuple(data["main"][2]): "出口 · 0.01 kg/s",
    }
    base = circuit.render(data, captions, animated=animated)
    dark = circuit.render(data, captions, animated=animated, theme="midnight")
    assert base != dark
    left, right = map(ET.fromstring, (base, dark))
    assert left.find("{*}rect").attrib.pop("fill") != right.find("{*}rect").attrib.pop(
        "fill"
    )
    assert ET.tostring(left) == ET.tostring(right)
    assert all(value in base for value in captions.values())
    assert ("prefers-reduced-motion" in base) == animated
    assert ("<use" in base) == animated


def test_static_fallback_retains_paths_and_figures():
    data = chain()
    data["main"].append(["工序01", "工序03"])
    base = circuit.render(data)
    still = circuit.render(data, animated=False)
    assert "<style>" not in still and "<use" not in still
    assert to_paths(ET.fromstring(still)) == to_paths(ET.fromstring(base))
    data["main"].reverse()
    assert to_paths(ET.fromstring(still)) == to_paths(
        ET.fromstring(circuit.render(data))
    )


def test_svg_escapes_text_and_uses_only_local_references():
    data = chain()
    text = '20 & <script>"test"</script>'
    svg = circuit.render(data, {tuple(data["main"][0]): text})
    root = ET.fromstring(svg)
    assert text in "".join(root.itertext()) and "<script>" not in svg
    assert not root.findall(".//{*}image")
    for element in root.findall(".//{*}use"):
        assert element.get("{http://www.w3.org/1999/xlink}href").startswith("#")


@pytest.mark.parametrize("captions", [[], {}, {("A", "B"): "test"}, "bad", None])
def test_label_validation(captions):
    if captions is None or captions == {}:
        assert circuit.cues(chain(), captions) == circuit.cues(chain())
    else:
        with pytest.raises(ValueError):
            circuit.render(chain(), captions)


@pytest.mark.parametrize("value", ["bad\u202e", "x" * 121, "a\nb", None, 10, ""])
def test_invalid_labels(value):
    with pytest.raises(ValueError):
        circuit.render(chain(), {("工序01", "工序02"): value})


@pytest.mark.parametrize("n", [2, 3, 6, 7, 11, 18, 30, 100])
def test_skip_and_return_paths_never_cross_an_unrelated_box(n):
    data = chain(n)
    stages = data["stages"]
    data["main"] += [[a, b] for a, b in zip(stages, stages[3:])]
    if n > 4:
        data["recycle"] += [[stages[-1], stages[1]]]
    svg = ET.fromstring(circuit.render(data))
    boxes = []
    for node in svg.findall(".//{*}g[@data-stage]"):
        x, y = map(int, re.findall(r"\d+", node.get("transform")))
        box = node.find("{*}rect")
        boxes.append((x, y, x + int(box.get("width")), y + int(box.get("height"))))
    assert len(boxes) == n
    for path in svg.findall(".//{*}path[@data-from]"):
        start, *legs = re.split(r"(?=[HV])", path.get("d"))
        x, y = map(int, start.removeprefix("M").split())
        for leg in legs:
            q = int(leg[1:])
            nx, ny = (q, y) if leg.startswith("H") else (x, q)
            for left, top, right, bottom in boxes:
                assert not (
                    left < x < right and min(y, ny) < bottom and max(y, ny) > top
                )
                assert not (
                    top < y < bottom and min(x, nx) < right and max(x, nx) > left
                )
            x, y = nx, ny
