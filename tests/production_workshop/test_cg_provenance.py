import json
from pathlib import Path

import pytest

from frametrace.cg_render import digest, recipe
from tools import cg_provenance as source


@pytest.mark.parametrize(
    "case",
    ["same", "old", "wrong", "alias", "broken", "precision", "tampered", "changed"],
)
def test_driver_binding_and_cache_changes(tmp_path, monkeypatch, case):
    work = tmp_path / "work"
    (work / "preview").mkdir(parents=True)
    (tmp_path / "physics").mkdir()
    master = work / "湿磨装配-材质细化.blend"
    master.write_bytes(b"master")
    (work / "preview/frames.json").write_bytes(b"map")
    (tmp_path / "physics/input.json").write_bytes(b"physics")
    truth = Path(source.DRIVER)
    plan = recipe(master, tmp_path, source.sha(master), "uhd", step=3)
    origin = tmp_path / truth.name
    origin.write_bytes(b"import never_execute" if case == "old" else truth.read_bytes())
    if case == "old":
        plan["driver"] = source.sha(origin)
    if case == "alias":
        origin.unlink()
        origin.symlink_to(truth)
    if case == "wrong":
        origin.write_bytes(b"other")
    if case == "precision":
        plan["spp"] = 2
    if case == "broken":
        master.write_bytes(b"tampered")
    plan["job"] = digest({k: v for k, v in plan.items() if k != "job"})
    if case == "tampered":
        plan["job"] = "1" * 64
    file = tmp_path / "plan.json"
    file.write_text(json.dumps(plan))
    saved = file.read_bytes()
    if case == "changed":
        monkeypatch.setattr(source, "read", lambda _: plan | {"driver": "other"})
    if case in {"old", "same"}:
        report = source.compare(tmp_path, tmp_path, origin)
        assert report["same_driver"] == (case == "same")
        assert (report["reviewer_recipe"] == plan["job"]) == (case == "same")
        assert len(report["mixed_shutter_ranges"]) == 11
        assert [238, 240] in report["mixed_shutter_ranges"]
        assert [241, 243] in report["mixed_shutter_ranges"]
        assert not report["runtime_verified"] and not report["signed_off"]
    else:
        with pytest.raises(ValueError):
            source.compare(tmp_path, tmp_path, origin)
    assert file.read_bytes() == saved
