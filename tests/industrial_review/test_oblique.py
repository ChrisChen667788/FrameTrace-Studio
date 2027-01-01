"""Independent prism controls, OCCT ellipse checks and topology failure cases."""

import math
from xml.etree import ElementTree

import pytest

from frametrace.industrial_review import run
from frametrace.industrial_review.oblique import SectionProbe
from tools.oblique_sections import fixture

pytest.importorskip("OCP")


def prism(count=48):
    points = [
        [24 * math.cos(math.tau * i / count), 24 * math.sin(math.tau * i / count), z]
        for z in (0, 40)
        for i in range(count)
    ]
    faces = []
    for i in range(count):
        j = (i + 1) % count
        faces.extend([[i, j, i + count], [i + count, j, j + count]])
    for i in range(1, count - 1):
        faces.extend([[0, i, i + 1], [count, count + i, count + i + 1]])
    return {"points_mm": points, "triangles": faces}


def test_supplied_prism_has_known_oblique_area_and_chord_error():
    data = fixture(0) | {"teaching_mesh": prism(), "tolerance_mm": 0.1}
    report = run(19, data | {"normal": [0.2, 0, 1]})
    assert report["state"] == "review" and report["mesh_source"] == "provided"
    assert report["material_area_mm2"] == pytest.approx(
        math.pi * 24**2 * math.sqrt(1.04)
    )
    ring = report["mesh_loops"][0]
    assert ring["distance_bound_mm"] == pytest.approx(
        24 * (1 - math.cos(math.pi / 48)) * math.sqrt(1.04)
    )
    assert ring["area_delta_mm2"] < 0
    assert ElementTree.fromstring(report["svg"]).tag.endswith("svg")
    assert (
        run(19, data | {"normal": [0.2, 0, 1], "tolerance_mm": 0.01})["state"]
        == "blocked"
    )


def test_missing_bore_not_silently_filled():
    data = fixture(0) | {
        "teaching_mesh": prism(),
        "holes": [{"x": 6, "y": 2, "radius_mm": 3}],
    }
    report = SectionProbe(data).section([-0.12, 0.18, 1])
    assert report["state"] == "blocked" and report["missing"] == [1]


def test_oblique_signed_normals_and_guard():
    probe = SectionProbe(fixture(2) | {"wall_guard_mm": 30})
    a = probe.section([0.1, 0.2, 1])
    b = probe.section([-0.1, -0.2, -1])
    assert a["mesh_loops"] == b["mesh_loops"] and a["state"] == "unresolved"
    assert [r["kind"] for r in a["cad_rings"]] == ["cut", "hole", "hole"]
    for n in ([0, 1, 0], [1, 0, 1], [0, 0, 0]):
        with pytest.raises(ValueError):
            probe.section(n)


def test_mesh_junction_rejected_and_preparation_copies_input():
    design = fixture(0) | {"teaching_mesh": prism(), "tolerance_mm": 0.1}
    design["teaching_mesh"]["points_mm"][0][2] = 19
    probe = SectionProbe(design)
    design["teaching_mesh"]["points_mm"][0][2] = 0
    with pytest.raises(ValueError, match="顶点"):
        probe.section([0, 0, 1])
    design["teaching_mesh"]["triangles"].pop()
    with pytest.raises(ValueError, match="闭壳"):
        SectionProbe(design)
