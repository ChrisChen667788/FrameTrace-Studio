"""Pure-data regressions for missing, changed, packed and advisory Blender assets."""

import hashlib
import json
from copy import deepcopy

import pytest

from frametrace.blend_deps import audit, portable_path, recover, validate_paths


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def asset(name, raw, *, links=(), weak=(), embedded=()):
    return {
        "id": name,
        "sha256": sha(raw),
        "links": list(links),
        "weak": list(weak),
        "embedded": list(embedded),
    }


ROOT = "studio.blend"
LIB = "parts/frame.blend"
MAP = "maps/外壳 A.png"
WEAK = "old/外壳 A.png"


@pytest.fixture
def project():
    files = {ROOT: b"project", LIB: b"part", MAP: b"paint"}
    graph = {
        "root": ROOT,
        "assets": [
            asset(ROOT, files[ROOT], links=[LIB, MAP], weak=[WEAK], embedded=["font"]),
            asset(LIB, files[LIB], links=[MAP, ROOT], weak=[MAP], embedded=["normal"]),
            asset(MAP, files[MAP]),
            asset("unused.blend", b"x", links=[WEAK], embedded=["unused"]),
            asset(WEAK, files[MAP]),
        ],
    }
    return graph, files


def test_cycle_optional_assets_and_packed_ownership(project):
    graph, files = project
    out = audit(graph, files)
    assert out["ok"] and out["state"] == "review" and out["issues"] == []
    assert not out["independent_acceptance"] and not out["manufacturing_approved"]
    assert out["required"] == out["verified"] == sorted(files)
    assert out["weak_only"] == [WEAK]
    assert out["unreachable"] == sorted(["unused.blend", WEAK])
    assert out["packed"] == [[LIB, "normal"], [ROOT, "font"]]
    assert json.loads(json.dumps(out, allow_nan=False)) == out
    assert not out["can_recover"]
    with pytest.raises(ValueError):
        recover(graph, files, files)


def test_weak_and_packed_names_do_not_replace_a_required_file(project):
    graph, files = project
    graph["assets"][0]["embedded"].append(MAP)
    files[WEAK] = files.pop(MAP)
    report = audit(graph, files, {WEAK: files[WEAK]})
    assert report["required"] == sorted([ROOT, LIB, MAP])
    assert report["missing"] == [MAP] and not report["ok"]
    assert report["issues"] == [
        {
            "id": MAP,
            "reason": "missing",
            "parents": sorted([ROOT, LIB]),
            "actual_sha256": None,
            "expected_sha256": sha(files[WEAK]),
        }
    ]
    assert report["conflicts"][0]["reason"] == "weak_only"
    assert not report["can_recover"] and not report["recoverable"]
    with pytest.raises(ValueError):
        recover(graph, files, {WEAK.lower(): files[WEAK]})


def test_missing_root_does_not_hide_broken_children(project):
    graph, fixtures = project
    out = audit(graph, {})
    assert out["missing"] == sorted(fixtures)
    assert len(out["issues"]) == 3 and not out["can_recover"]
    assert recover(graph, {}, fixtures) == fixtures


def test_recovery_is_explicit_verified_and_atomic(project):
    graph, original = project
    damaged = {LIB: b"changed-private-data", ROOT: original[ROOT]}
    rescue = {"backup/map-01.png": original[MAP], "parts/copy.blend": original[LIB]}
    before = deepcopy((graph, damaged, rescue))
    report = audit(graph, damaged, rescue)
    assert report["state"] == "blocked" and report["can_recover"]
    assert report["missing"] == [MAP] and report["mismatch"] == [LIB]
    assert report["issues"][1]["actual_sha256"] == sha(damaged[LIB])
    assert report["recoverable"] == [
        {"id": MAP, "source": "backup/map-01.png", "sha256": sha(original[MAP])},
        {"id": LIB, "source": "parts/copy.blend", "sha256": sha(original[LIB])},
    ]
    assert "changed-private-data" not in json.dumps(report)
    repaired = recover(graph, damaged, rescue)
    assert repaired is not damaged and repaired == original
    assert audit(graph, repaired)["ok"]
    assert before == (graph, damaged, rescue)
    # Partial and wrong-content candidates must not silently replace anything.
    with pytest.raises(ValueError):
        recover(graph, damaged, {MAP: original[MAP], LIB: b"also wrong"})
    assert before == (graph, damaged, rescue)


def test_duplicate_candidates_never_picked_by_name_or_order(project):
    graph, damaged = project
    content = damaged.pop(MAP)
    rescue = {MAP: content, "another.png": content}
    report = audit(graph, damaged, rescue)
    assert report == audit(graph, damaged, dict(reversed(list(rescue.items()))))
    assert not report["recoverable"] and not report["can_recover"]
    assert report["conflicts"][0]["candidates"] == sorted(rescue)
    with pytest.raises(ValueError):
        recover(graph, damaged, rescue)


def test_shared_digest_ambiguous_targets(project):
    graph, files = project
    graph["assets"][0]["links"].append("other.png")
    graph["assets"].append(asset("other.png", files[MAP]))
    rescue = {"copy.png": files.pop(MAP)}
    report = audit(graph, files, rescue)
    assert report["missing"] == [MAP, "other.png"]
    assert {row["id"] for row in report["conflicts"]} == {MAP, "other.png"}
    assert report["recoverable"] == [] and not report["can_recover"]


def test_unlisted_scripts_and_wrong_optional_bytes_block_delivery(project):
    graph, files = project
    files.update({"unlisted.py": b"never-run", "unused.blend": b"other"})
    out = audit(graph, files)
    assert out["unexpected"] == ["unlisted.py"]
    assert out["mismatch"] == ["unused.blend"]
    assert not out["ok"] and not out["can_recover"]


def test_long_graph_does_not_depend_on_python_recursion_depth():
    n = 1500
    names = [f"lib/{i}.blend" for i in range(n)]
    files = {name: name.encode() for name in names}
    rows = [
        asset(name, files[name], links=[names[(i + 1) % n]])
        for i, name in enumerate(names)
    ]
    del files[names[2]]
    del files[names[-1]]
    out = audit({"root": names[0], "assets": rows}, files)
    assert len(out["required"]) == n and out["missing"] == sorted([names[2], names[-1]])


@pytest.mark.parametrize(
    "name",
    [
        "",
        "/a",
        r"C:\tmp\f",
        "a/../b",
        "a/./b",
        "a///b",
        "a/",
        ".hidden",
        "a\u202eb",
        "a\x00b",
        "a\tb",
        "a\nb",
        "a:b",
        "a ",
        "bin/.git/config",
        "a.",
        "a/CON.txt",
        "a/prn .txt",
        "NUL",
        "lpt9.bin",
        "COM².txt",
        "data/%2e%2e",
        "x" * 241,
        "图" * 81,
        "e\u0301.txt",
        None,
        True,
        b"foo",
    ],
)
def test_reject_nonportable_names(name):
    with pytest.raises(ValueError):
        portable_path(name)


@pytest.mark.parametrize(
    "names",
    [
        ["A", "a"],
        ["A", "A"],
        ["a", "A/b"],
        ["a/b", "a"],
        ["abc/B", "Abc/c"],
        ["ß.txt", "ss.TXT"],
        None,
        "file.txt",
    ],
)
def test_file_or_directory_conflicts(names):
    with pytest.raises(ValueError):
        validate_paths(names)


@pytest.mark.parametrize(
    "field,value",
    [
        ("links", ["undeclared"]),
        ("links", [LIB, LIB]),
        ("links", "file"),
        ("weak", [None]),
        ("weak", [str(i) for i in range(101)]),
        ("embedded", ["../escape"]),
        ("sha256", "0" * 63),
        ("sha256", "A" * 64),
        ("sha256", None),
        ("extra", "field"),
    ],
)
def test_bad_manifest_rows_rejected_even_if_all_files_present(project, field, value):
    manifest, files = project
    manifest["assets"][0][field] = value
    with pytest.raises(ValueError):
        audit(manifest, files)


def test_malformed_manifest_and_unknown_content_types(project):
    graph, files = project
    for bad in (
        None,
        {},
        graph | {"root": "other.blend"},
        graph | {"extra": 1},
        graph | {"assets": []},
        graph | {"assets": graph["assets"] * 2},
    ):
        with pytest.raises(ValueError):
            audit(bad, files)
    for payload in (
        [],
        {ROOT: bytearray(b"mutable")},
        {"../file": b"data"},
        {1: b"no"},
    ):
        with pytest.raises(ValueError):
            audit(graph, payload)
        with pytest.raises(ValueError):
            audit(graph, files, payload)
