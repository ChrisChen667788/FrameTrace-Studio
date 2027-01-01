"""Regression probes for X204 triangle contact checks, including shared geometry."""

import json

import pytest

from frametrace.geometry_next import winding
from frametrace.geometry_next.self_contact import examine
from tools.winding_review import inspect


@pytest.mark.parametrize(
    "other,expected",
    [
        ([[1, 1, -3], [1, 1, 3], [5, 1, 2]], True),
        ([[5, 3, -1], [3, 5, 1], [5, 5, 3]], False),
        ([[0, 0, 0], [1, 0, 0], [0, 1, 0]], True),
        ([[1, 1, 0], [1, 2, 0], [2, 1, 0]], True),
        ([[2, -1, 0], [3, -1, 0], [2, 5, 0]], True),
        ([[3, 3, 0], [3, 4, 0], [4, 4, 0]], False),
        ([[4, 0, 0], [5, 1, 1], [5, 0, 0]], True),
        ([[1, 1, 1e-10], [1, 2, 1e-10], [2, 1, 1e-10]], False),
    ],
)
def test_unrelated_faces(other, expected):
    pts = [[0, 0, 0], [4, 0, 0], [0, 4, 0], *other]
    for faces in ([[0, 1, 2], [3, 4, 5]], [[4, 3, 5], [2, 1, 0]]):
        report = examine(pts, faces)
        assert report["complete"] and report["contacts"] == int(expected)


@pytest.mark.parametrize("z", [0, 1e-8])
def test_folding_past_edge(z):
    pts = [[0, 0, 0], [5, 0, 0], [0, 5, 0], [0, -5, 0], [2, 1, z]]
    assert not examine(pts, [[0, 1, 2], [1, 0, 3]])["contacts"]
    assert examine(pts, [[0, 1, 2], [1, 0, 4]])["contacts"] == int(z == 0)


def test_shared_vertex_can_hide_crossing():
    pts = [
        [0, 0, 0],
        [5, 0, 0],
        [0, 5, 0],
        [2, 1, -1],
        [2, 1, 1],
        [-1, 1, 0],
        [-2, 0, 0],
    ]
    assert examine(pts, [[0, 1, 2], [0, 3, 4]])["examples"] == [[0, 1]]
    assert not examine(pts, [[0, 1, 2], [0, 5, 6]])["contacts"]


def shell(crossing=True):
    pts = [[-2, -1, 0], [2, -1, 0], [2, 1, 0], [-2, 1, 0], [0, 0, 3], [0, 0, -3]]
    if crossing:
        pts[1], pts[2] = pts[2], pts[1]
    return {
        "points_mm": pts,
        "triangles": [[i, (i + 1) % 4, p] for p in (4, 5) for i in range(4)],
    }


def test_closed_bow_tie_has_no_automatic_patch(tmp_path):
    source = tmp_path / "raw.json"
    source.write_text(json.dumps(shell()))
    out = tmp_path / "review"
    response = inspect(source, out)
    assert response["data"]["state"] == "blocked"
    report = json.loads((out / "winding-audit.json").read_text())
    assert (
        report["topology"]["boundary_edges"]
        == report["topology"]["nonmanifold_edges"]
        == 0
    )
    assert (
        report["self_intersection_checked"] and report["self_contact"]["contacts"] > 0
    )
    assert not (out / "oriented.json").exists()
    assert (out / "original.json").read_bytes() == source.read_bytes()
    with pytest.raises(FileExistsError):
        inspect(source, out)


def test_valid_offset_shell_has_no_false_positive():
    mesh = shell(False)
    mesh["points_mm"] = [
        [8e8 + x / 1024, -7e8 + y / 1024, 6e8 + z / 1024]
        for x, y, z in mesh["points_mm"]
    ]
    result = winding.review(mesh)
    assert result["state"] == "review" and result["self_intersection_checked"]
    assert (
        not result["self_contact"]["contacts"] and not result["manufacturing_approved"]
    )


def test_budget_exhaustion_is_not_a_pass(monkeypatch):
    mesh = shell(False)
    for options in ({"max_pairs": 0}, {"max_nodes": 0}):

        def limited(points, faces, options=options):
            return examine(points, faces, **options)

        monkeypatch.setattr(winding, "examine", limited)
        report = winding.review(mesh)
        assert report["state"] == "blocked" and not report["self_intersection_checked"]
        assert "triangles" not in report and "超限" in report["self_contact"]["reason"]
