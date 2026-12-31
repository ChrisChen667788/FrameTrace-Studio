"""Synthetic timing/receipt regressions only. No human or transfer observations."""

import pytest

from frametrace import blend_takeover as native
from frametrace import blend_texture as surface
from frametrace.blend_bundle import ROOT, digest, encode, pack
from tools import handoff_study as study

from . import test_blend_texture as texture

original_files = texture.original_files
textured = texture.textured


def timeline(*types, spacing=10, start=10000):
    return [
        [kind, i * spacing, start + i * spacing]
        for i, kind in enumerate(("start", *types))
    ]


def test_split_includes_retries_and_excludes_wait_and_pause():
    result = study.replay(
        timeline("retry", "wait", "work", "rebuilt", "pause", "work", "derived")
    )
    assert result["wall_ms"] == 70
    assert (result["work_ms"], result["wait_ms"], result["pause_ms"]) == (50, 10, 10)
    assert result["stages"]["rebuild"] == {
        "work_ms": 30,
        "wait_ms": 10,
        "pause_ms": 0,
        "retries": 1,
    }
    assert result["stages"]["derive"]["work_ms"] == 20


@pytest.mark.parametrize(
    "rows",
    [
        [],
        timeline("derived"),
        timeline("rebuilt", "rebuilt", "derived"),
        timeline("wait", "rebuilt"),
        timeline("pause", "wait", "work"),
        timeline("retry", "work"),
        timeline("rebuilt", "derived", "abort"),
        timeline("abort", "work"),
        timeline("retry", "rebuilt"),
        timeline("wait", "work", "abort", spacing=0),
        [["start", 0, 100], ["abort", 120, 6000]],
        [["start", 0, 100], ["abort", True, 101]],
        [["start", 0, 100], ["abort", 86_400_001, 86_400_101]],
    ],
)
def test_reject_invalid_timing(rows):
    with pytest.raises(ValueError):
        study.replay(rows)


@pytest.fixture
def case(tmp_path, textured):
    def issue(folder, files, parent=None, **extra):
        folder.mkdir(exist_ok=True)
        raw, check, index = native.seal(files)
        receipt = native.emit(
            folder, files, raw, check, index, reopened=True, wrote=True
        )
        if parent:
            receipt.update(
                parent_manifest_sha256=parent["manifest_sha256"],
                source_archive_sha256=parent["archive_sha256"],
                **extra,
            )
        (folder / "receipt.json").write_bytes(encode(receipt))
        return raw, receipt

    raw, receipt = issue(tmp_path, textured)
    (tmp_path / "reopen").mkdir()
    (tmp_path / "reopen/receipt.json").write_bytes(encode(receipt))
    label = {
        **textured,
        ROOT: b"label-copy",
        "scene.json": encode(
            {**study.decode(textured["scene.json"]), "label": "FT-002"}
        ),
    }
    _, mid = issue(tmp_path / "label-copy", label, receipt)
    replacement = texture.png("blue")
    expected, change = surface.plan(label, replacement)
    derived = {
        **label,
        ROOT: b"texture-copy",
        "surface.png": replacement,
        "scene.json": encode(expected),
    }
    issue(tmp_path / "texture-copy", derived, mid, texture_change=change)
    brief = b"<script>alert(1)</script>"
    (tmp_path / "任务书.txt").write_bytes(brief)
    (tmp_path / "replacement.png").write_bytes(replacement)
    lesson = pack({ROOT: derived[ROOT], "新课.txt": b"FT-002 face\nswitch camera"})
    (tmp_path / "lesson.zip").write_bytes(lesson)
    plan = study.freeze(raw, encode(receipt), brief, "FT-002", replacement)
    run = {
        "participant": "P000",
        "device": "D000",
        "arm": "source",
        "schema": study.SCHEMA,
        "events": timeline("wait", "work", "rebuilt", "derived"),
        "mode": "practice",
        "plan": digest(encode(plan)),
        "rebuilt": digest(encode(receipt)),
        "lesson": digest(lesson),
    }
    return plan, run


def test_practice_is_not_a_signoff(tmp_path, case):
    plan, run = case
    report = study.verify(encode(plan), encode(run), tmp_path)
    assert report["timing"]["work_ms"] == 30
    assert report["state"] == "review"
    assert report["mode"] == "practice"
    assert not any(
        report[k]
        for k in ("human_verified", "cross_device_verified", "independent_acceptance")
    )
    assert "observed_saving_pct" not in report
    assert str(tmp_path) not in str(report)
    run.update(events=timeline("wait", "abort"), lesson=None, rebuilt=None)
    assert study.verify(encode(plan), encode(run), tmp_path)["state"] == "aborted"


@pytest.mark.parametrize(
    "field,value",
    [
        ("arm", "baseline"),
        ("mode", "approved"),
        ("participant", "person@example.org"),
        ("device", "machine"),
        ("lesson", "0" * 64),
        ("rebuilt", "0" * 64),
        ("independent_acceptance", True),
        ("plan", "a" * 64),
    ],
)
def test_invalid_submission(tmp_path, case, field, value):
    plan, run = case
    run[field] = value
    with pytest.raises(ValueError):
        study.verify(encode(plan), encode(run), tmp_path)


@pytest.mark.parametrize(
    "path",
    [
        "任务书.txt",
        "replacement.png",
        "receipt.json",
        "handoff.zip",
        "label-copy/receipt.json",
        "label-copy/handoff.zip",
        "texture-copy/receipt.json",
        "texture-copy/handoff.zip",
        "reopen/receipt.json",
        "lesson.zip",
    ],
)
def test_changed_evidence(tmp_path, case, path):
    plan, run = case
    (tmp_path / path).write_bytes(b"{}")
    with pytest.raises(ValueError):
        study.verify(encode(plan), encode(run), tmp_path)


@pytest.mark.parametrize(
    "bad",
    [
        "source_archive_sha256",
        "parent_manifest_sha256",
        "texture_change",
        "source_hashes",
        "independent_acceptance",
    ],
)
def test_false_texture_claim(tmp_path, case, bad):
    plan, run = case
    path = tmp_path / "texture-copy/receipt.json"
    data = study.decode(path.read_bytes())
    data[bad] = True
    path.write_bytes(encode(data))
    with pytest.raises(ValueError):
        study.verify(encode(plan), encode(run), tmp_path)


@pytest.mark.parametrize(
    "native_body,script",
    [
        (b"label-copy", b"FT-002\nother"),
        (b"texture-copy", b"single line"),
        (b"texture-copy", b"FT-002\n \n"),
    ],
)
def test_lesson_must_use_final_asset_and_new_script(
    tmp_path, case, native_body, script
):
    plan, run = case
    payload = pack({ROOT: native_body, "新课.txt": script})
    run["lesson"] = digest(payload)
    (tmp_path / "lesson.zip").write_bytes(payload)
    with pytest.raises(ValueError):
        study.verify(encode(plan), encode(run), tmp_path)


def test_cli_freeze_no_overwrite_and_no_injection(tmp_path, case, capsys):
    plan, run = case
    out = tmp_path / "sheet"
    command = [
        "freeze",
        "--source",
        tmp_path / "handoff.zip",
        "--receipt",
        tmp_path / "receipt.json",
        "--texture",
        tmp_path / "replacement.png",
        "--brief",
        tmp_path / "任务书.txt",
        "--label",
        "FT-002",
        "--out",
        out,
    ]
    assert study.main(list(map(str, command))) == 0
    assert (out / "plan.json").read_bytes() == encode(plan)
    page = (out / "接手计时.html").read_text()
    assert "<script>alert(1)" not in page and "&lt;script&gt;alert(1)" in page
    assert 'value="baseline" disabled' in page
    assert study.main(list(map(str, command))) == 1
    (out / "run.json").write_bytes(encode(run))
    capsys.readouterr()
    assert (
        study.main(
            [
                "verify",
                "--plan",
                str(out / "plan.json"),
                "--run",
                str(out / "run.json"),
                "--folder",
                str(tmp_path),
            ]
        )
        == 0
    )
    assert study.decode(capsys.readouterr().out)["mode"] == "practice"


def test_pair_requires_distinct_people_and_nonoverlapping_sessions(tmp_path, case):
    # Unit-test the arithmetic and eligibility predicates with invented data only.
    plan, run = case
    for name in ("baseline.zip", "rebuild.zip"):
        (tmp_path / name).write_bytes(name.encode())
    plan["baseline"] = digest(b"baseline.zip")
    run.update(plan=digest(encode(plan)), mode="observed")
    with pytest.raises(ValueError, match="复开回执"):
        study.verify(encode(plan), encode(run), tmp_path)
    opened = tmp_path / "reopen" / "receipt.json"
    receipt = study.decode(opened.read_bytes())
    for signature, start, finish in [
        ("0" * 64, 10001, 10020),
        (run["plan"], 9000, 10020),
        (run["plan"], 10001, 10031),
        (run["plan"], 10015, 10004),
        (run["plan"], 10001, 10020),
    ]:
        receipt["observation"] = {
            "plan": signature,
            "started_ms": start,
            "finished_ms": finish,
        }
        opened.write_bytes(encode(receipt))
        run["rebuilt"] = digest(encode(receipt))
        if signature == run["plan"] and (start, finish) == (10001, 10020):
            break
        with pytest.raises(ValueError, match="复开回执"):
            study.verify(encode(plan), encode(run), tmp_path)
    a = study.verify(encode(plan), encode(run), tmp_path)
    (tmp_path / "lesson.zip").write_bytes(b"other")
    control = {
        **run,
        "arm": "baseline",
        "participant": "P999",
        "rebuilt": digest(b"rebuild.zip"),
        "lesson": digest(b"other"),
        "events": timeline("rebuilt", "derived", spacing=20, start=12000),
    }
    b = study.verify(encode(plan), encode(control), tmp_path)
    result = study.paired(a, b)
    assert (
        result["observed_saving_pct"] == 25
        and result["independent_acceptance"] is False
    )
    for anomaly in (
        {"participant": "P000"},
        {"device": "D002"},
        {"plan": "0" * 64},
        {"state": "aborted"},
        {"mode": "practice"},
        {"start_ms": 10000},
    ):
        with pytest.raises(ValueError):
            study.paired(a, {**b, **anomaly})


def test_duplicate_keys_are_rejected():
    with pytest.raises(ValueError, match="重复"):
        study.decode('{"mode":"practice","mode":"observed"}')
