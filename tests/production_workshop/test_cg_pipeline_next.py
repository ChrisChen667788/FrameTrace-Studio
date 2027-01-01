import json

import pytest

from frametrace import cg_delivery_next as inv
from frametrace import cg_delivery_next_io as io
from frametrace.cg_assembly_next import Scene, fixture
from frametrace.cg_assembly_next_handoff import report
from frametrace.cg_edit_next import signature
from frametrace.cg_edit_next_delivery import bundle
from tools import cg_pipeline_next as pipeline


@pytest.fixture
def source(tmp_path, monkeypatch):
    root = tmp_path.resolve() / "model"
    root.mkdir()
    monkeypatch.setattr(pipeline, "RESERVE", 0)
    model = fixture(1, 1)
    io.write(root / "assembly.json", model)
    io.write(root / "report.json", report(Scene(model)))
    io.write(
        root / "assessment.json",
        {
            "schema": "frametrace.cg.dynamics-window.1",
            "calibrated": False,
            "signed_off": False,
            "time": {"convergence_proven": False},
            "diagnostics": {
                "base": {
                    "budget": {
                        "physical_energy_closed": False,
                        "physical_torque_closed": False,
                    }
                }
            },
        },
    )
    p = {
        "fps": "24000/1001",
        "assets": {
            "mill": {
                "fps": "24000/1001",
                "frames": 240,
                "sha256": "a" * 64,
                "views": [[12, "one"], [240, "two"]],
            }
        },
        "clips": [
            {
                "id": "shot",
                "start": 0,
                "stop": 13,
                "track": "V1",
                "asset": "mill",
                "src": 0,
                "label": "one",
                "speed": 1,
            }
        ],
        "locks": [],
    }
    files, manifest = bundle(p, {"base": signature(p), "operations": []})
    folder = root / "cuts"
    folder.mkdir()
    for key, val in files.items():
        (folder / key).write_bytes(val)
    io.write(folder / "manifest.json", manifest)
    return (
        "mill",
        root,
        root / "assessment.json",
        folder,
        signature(manifest),
        root.parent / "out",
    )


def test_collected_review(source):
    result = pipeline.collect(*source)
    out = source[-1]
    doc = io.read(out / "snapshot.json")
    assert doc["fps"] == [24000, 1001] and doc["length"] == 13
    assert result["wrong_view_frames_inclusive"] == [[13, 13]]
    assert {"unconverged", "wrong_view"} <= set(result["issues"])
    assert not result["signed_off"] and not inv.inspect(out / "source", doc)
    assert not list((out / "source").rglob("*.html"))
    assert doc["items"]["chapters"]["inputs"] == ["marks"]
    assert pipeline.check_cut(out / "source", source[-2])["fps"] == "24000/1001"
    with pytest.raises(ValueError):
        pipeline.check_cut(out / "source", "0" * 64)
    assert io.review(out / "source", doc, "2027-01-01")["blockers"] == ["rights"]


@pytest.mark.parametrize("case", ["manifest", "summary", "cut", "simulation"])
def test_mixed_sources_rejected(source, case):
    project, root, sim, folder, pin, out = source
    if case == "manifest":
        pin = "b" * 64
    else:
        path = {
            "summary": root / "report.json",
            "cut": folder / "timeline.json",
            "simulation": sim,
        }[case]
        path.write_text(json.dumps(json.loads(path.read_text()) | {"signed_off": True}))
    with pytest.raises(ValueError):
        pipeline.collect(project, root, sim, folder, pin, out)
    assert not out.exists()
